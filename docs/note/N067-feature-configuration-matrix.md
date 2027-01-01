# N067 Feature configuration matrix: mandatory versus optional

Status: documentation only (Sonnet 5.5, accessed 2026-10-08); read-only inspection of committed files; no code run, no model, no network; not independently reviewed.

## Purpose

One table the user can review once: which product features are always on, which must be configured, which are optional and with what default. Used for the one-time default review (section "Decisions the user may want to change"). Nothing here proposes a change to code.

## Sources and how to read them

| Tag | Content | Version read |
|---|---|---|
| `C:n` | `src/image_correction/config.py` | `main` 92e622b |
| `D:n`, `H:n` | `configs/dev.yaml`, `configs/linux-h200.yaml` | `main` 92e622b |
| `R:n`, `E:n` | `configs/README.md`, `docs/editors.md` | `main` |
| `DI:n` | `tasks/DECISIONS_INDEX.md`; `ST:n` = `tasks/STATUS.md` | `main` (decisions 1-184) |
| `I:file:n` | file at `r3-integration-20261008` | 59f5541 (contains A1, A2 DV2+E2, A3, QCS, QPREF) |
| `P:file:n` | file at `r3-prec-20261008` | 4e49fe2 (committed HEAD only; reviews FAIL, ST:293) |
| `Q:file:n` | file at `r3-sqlite-driver-20261008` | 54898a4 |
| `E3:` | `r3-a2-digest-v2-20261007` | ae30a34 (E3 fixes 7-10; not an ancestor of integration) |

Class meanings: `mandatory-config` = the loader rejects a profile that omits the key (either no source default, or a "must declare every setting" validator such as C:851, C:1531, C:1853, C:3337, C:4366, C:5809-5821, so a source default in C is inert). `required-invariant` = fixed in code (Literal or fixed rule), not a user setting. `optional-default-on` / `optional-default-off` = may be omitted or changed, default as stated. `choice` = one of several values.

"Default" gives the tracked-profile value first (`D`/`H`), then the pydantic source default if one exists (`C`). Status `main` means in the main checkout. `unverified` marks anything I could not confirm.

## Matrix

### 1. VLM planning and requirement ledger

| # | Feature | Class | Key path(s) | Default (where) | Status | Evidence |
|---|---|---|---|---|---|---|
| 1.1 | Requirement planner present and enabled | required-invariant | `requirement_planner.enabled` | `Literal[True]`; block itself may be null for profiles without Qwen | main | C:3310, R:15 |
| 1.2 | Planner provider is the configured planner role | required-invariant | `requirement_planner.provider` | `str`, must equal `vlm.roles.planner` (R3-VLM-SELECT) | main | `config.py` `RequirementPlannerSettings` |
| 1.3 | Planner admission and timeouts | mandatory-config | `requirement_planner.{max_concurrent_requests,max_queue_depth,request_timeout_seconds,cleanup_timeout_seconds,max_response_bytes}` | YAML 2 / 16 / 180 s / 25 s / 1 MiB (D:1139-1143); src defaults equal (C:3312-3316), inert | main | C:3335-3337, D:1136-1143 |
| 1.4 | Coverage and audit protocol | mandatory-config | `requirement_planner.{include_source_image,max_atomic_excerpt_units,min_blocking_uncovered_run_units,max_uncovered_unit_fraction,audit_protocol}` | false / 4 / 1 / 0.34 / `observation_first_v1` (D:1144-1148); no src default | main | C:3318-3324, R:46 |
| 1.5 | VLM identity: Qwen3.5-2B GGUF UD-Q2_K_XL + mmproj-F16, llama.cpp b10883 | mandatory-config | `vision.{model_alias,quantization_variant,artifact_*,gguf_*,mmproj_*,runtime_*}` | pinned in YAML (D:29-54); src defaults repeat them but `vision` must declare all keys except `weight_quantization` | main | C:850-851, C:85, D:20-54 |
| 1.6 | VLM deployment | choice | `vision.deployment_mode` managed_local / external (external needs explicit HTTPS, remote-endpoint authorization, key file) | managed_local (D:24; src C:758) | main | R:13, C:758 |
| 1.7 | VLM runtime | choice | `vision.runtime` llama_cpp / vllm / sglang (managed-local accepts only llama_cpp) | llama_cpp (D:23); no src default | main | C:757, R:15 |
| 1.8 | Thinking per stage | optional-default-off | `vision.thinking`, `thinking_budget_tokens`, `stage_overrides.{planner,audit,verification}` | false / null / null (D:59-76); `thinking` has no src default (C:803) | main | D:58-76, DI:36 (decision 21) |
| 1.9 | Structured-output mode | choice | `vision.structured_output` json_schema / json_object | json_schema (D:61); no src default | main | C:805, R:16 |
| 1.10 | Verifier selection and protocol | choice | `verification.{provider_id,model_id,protocol,timeout_seconds,independence_scope}`: qwen / claude-api; observation_first_v1 / full_payload_v06 | qwen, qwen35-2b, observation_first_v1, 120.0, trust_all (D:3-8); no src default | main | C:5787-5805, cross-check C:5885-5936, R:46 |
| 1.11 | Sampling and context | mandatory-config | `vision.{sampling_*,context_size,max_output_tokens,image_*_tokens,server_parallel_slots,server_gpu_layers}` | temp 0.0, top_p 0.95, top_k 40, min_p 0.05, ctx 28672, out 8192 (R3-TOKEN-CONFIG), image tokens 1024/1024, slots 2, GPU layers 25 (D:62-98); src GPU layers 99 (C:831) | main | D:61-98, C:806-831 |
| 1.12 | VLM transport retries | required-invariant | `vision.transport_retries` | `Literal[0]` | main | C:829 |
| 1.13 | Reasoning-text evidence | mandatory-config | `vision.reasoning_evidence.{persist_reasoning_text,output_directory,on_write_failure,retention_seconds,max_records}` | false / ./runs/vlm-evidence / fail / 604800 / 10000 (D:77-82); H uses `warn_and_continue` (H:72) | main | C:655-664, R:15 |
| 1.14 | VLM network gateway (`vision.service`) | mandatory-config | `vision.service` (null in full profile) / `services/vlm.example.yaml` | null (D:109); listener fields required when set | main | R:204-218; example file contents not read, unverified |
| 1.15 | Gemini planner fallback | optional-default-off | `requirement_planner.gemini_fallback.enabled` (needs `policy.allow_cloud`) | false (D:1153); src default false (C:3281) | main | C:5217, D:1152-1157 |
| 1.16 | Gemini planner call ceiling | mandatory-config | `requirement_planner.gemini_planner_logical_call_limit` (at least 1; storage-bound 2^63-1) | 6 (D:1151); ledger path src default `./.tmp/gemini-call-ledger.sqlite3` (C:3325) | main | C:3327, R:40-44 |
| 1.17 | Evaluation-only Gemini diagnostic arm | optional-default-off | `vlm_diagnostic` (key must be declared; null or `enabled:false`) | `enabled:false`, `max_paid_calls` 25 in dev (D:1180-1187); null in H (H:666); enabled only from ignored `*.local.yaml` | main | C:5816, C:5205, R:73-77 |
| 1.18 | Missing-object placement planning (C2/F4) | optional-default-on | `placement_planning.*` (block must be declared; null or `enabled:false` sends such requirements to review) | enabled; occlusion 0.2, call timeout 90 s in dev (D:1164-1175); 0.3 / 60 s in H (H:672-682); all fields required | main | C:5821, C:4580-4601, R:50-71 |
| 1.19 | Placement approval policy | choice | `policy.placement_approval` review_required / approved_scope | review_required (D:1372, H:671); src default same (C:4036) | main | C:4036 |
| 1.20 | Placement editor seed | optional-default-off | `correction.review.placement_editor_seed` | null (D:1443); src default null (C:4203) | main | C:4203 |
| 1.21 | Attested placement guard (decision 148) | optional-default-on | `placement_semantic_guard` (absent = every F4 attestation refused) | starter table, languages [en] (I:dev.yaml:1200) | r3-integration | I:config.py:5249-5336, I:README diff |
| 1.22 | Extra VLM call budget | optional-default-on | `execution.max_extra_vlm_calls` | 1 (D:1384); src default 1 (C:4057) | main | C:4057 |
| 1.24 | VLM family and model selection (stronger VLM on H200; Qwen3.5-2B stays the 8 GB default) | choice | no key yet | 2B GGUF today (row 1.5) | planned (decision 185, not implemented) | DI:201 |
| 1.23 | Human review of candidates | choice | `correction.review.mode` always_review / policy_selectable / automatic | policy_selectable (D:1444, H:632); no src default | main | C:4200; see Unverified U1 on `automatic` |

### 2. Masking / SAM 3

| # | Feature | Class | Key path(s) | Default (where) | Status | Evidence |
|---|---|---|---|---|---|---|
| 2.1 | SAM 3 through Transformers backend | required-invariant | `segmentation.backend` | `Literal["transformers_sam3"]`; `sam3_adapter_config_from_settings` refuses any other backend | main | C:1237, CLAUDE.md s10 |
| 2.2 | Pinned snapshot, offline start | required-invariant | artifact repo/revision; offline loading is safety-bound in source (`sam3_adapter.py:74,102,155` hard-wire `local_files_only=True`; `config.OFFLINE_ARTIFACT_LOADING` is the digest/CLI record), the old `local_files_only`/`offline_only_startup` keys are refused | facebook/sam3 3c879f39 (D:117-122) | main | `sam3_adapter.py:155` |
| 2.3 | SAM device, dtype, attention | choice | `segmentation.{device,dtype,attention_backend}` | cuda / bfloat16 / sdpa (D:123-125, H:115-116); src same (C:1250-1252) | main | C:1250-1252 |
| 2.4 | Mask thresholds, vision-feature reuse | optional-default-on | `segmentation.{instance_threshold,mask_threshold,reuse_vision_features}` | 0.5 / 0.5 / true (D:126-128); src same (C:1253-1255) | main | C:1253-1255 |
| 2.5 | SAM admission, batching, deadline | optional-default-on | `segmentation.{max_queue_depth,max_batch_size,max_concurrent_requests,batch_window_milliseconds,request_deadline_seconds,max_queries_per_request}` | 32 / 2 / 2 / 10 ms / 120 s / 16 (D:129-138); src same (C:1256-1265); no "must declare" validator for SAM | main | C:1256-1265 |
| 2.6 | SAM startup deadline | mandatory-config | `segmentation.worker_startup_timeout_seconds` (null for external) | 180 s (D:139); src default null (C:1268) | main | R:132 |
| 2.7 | SAM GPU topology | optional-default-on | `segmentation.{gpu_ids,gpu_count,max_gpu_workers,max_cpu_workers}` | [0] / 1 / 1 / 1 (D:140-143); src same (C:1269-1272) | main | C:1269-1272 |
| 2.8 | SAM deployment | choice | `segmentation.deployment_mode` managed_local / external | managed_local (D:112; src C:1238) | main | R:18 |
| 2.9 | SAM unload when idle | required-invariant | `resource_residency`, `idle_grace_seconds`, `allow_warm_pool` | unload_when_idle / 0 / false | main | C:1286-1288, R:110 |
| 2.10 | SAM TF32 switch | optional-default-off | `segmentation.allow_tf32` | false (src, P:config.py:1280; P:dev.yaml:125) | in-progress | P:config.py:1280, P:dev.yaml:125 |

### 3. Editors and routes

| # | Feature | Class | Key path(s) | Default (where) | Status | Evidence |
|---|---|---|---|---|---|---|
| 3.1 | Ordered correction routes | mandatory-config | `correction.candidate_policy.ordered_service_ids` | main dev `[flux2-klein-images-edit, sdxl-images-edit]` (D:1447); integration dev `[qwen-image-images-edit, flux2-klein-images-edit, sdxl-images-edit]` (I:dev.yaml:1538); H `[sdxl-images-edit]` (H:635) | main (YAML) / r3-integration (Qwen first, decision 169a) | C:4208, DI:185 |
| 3.2 | Candidate policy mode | choice | `correction.candidate_policy.mode` single / ordered / capability_aware | ordered (D:1446); no src default | main | C:4207 |
| 3.3 | Edit rounds | mandatory-config | `execution.max_edit_rounds` (same-editor re-edit rounds since decision 282c; no longer tied to the route count) | D 2 (D:1383), I 3 (I:dev.yaml:1468), H 1 (H:571); src default 1 (C:4056) | main / r3-integration | R:284 |
| 3.4 | SDXL inpainting route (managed) | optional-default-on | `editor.local_services.sdxl`, `editor.services.sdxl-images-edit`, `editor.openai_images_routes.sdxl-images-edit` | enabled, production_eligible, 20 steps, guidance 8.0, strength 0.99, CPU offload true (D:464-508, D:1076-1087); SDXL repo/revision pinned (C:139) | main | D:464-520, E:20 |
| 3.5 | SDXL negative prompt | optional-default-off | `editor.local.negative_prompt` | null (I:dev.yaml:546); src default null | r3-integration | I:config.py:1861-1862 |
| 3.6 | FLUX.2 Klein 4B route (managed, native mask) | optional-default-on | `editor.local_services.flux2-klein`, `editor.services.flux2-klein-images-edit` | enabled, production_eligible true, references off, 4 steps, guidance 8.0, strength 0.8 (D:585-661, D:1088-1099) | main | D:585-661, DI:16 (decision 2) |
| 3.7 | Qwen-Image-2.1 route (managed WeeLLM, no mask) | optional-default-on | `editor.local_services.qwen-image`, `editor.services.qwen-image-images-edit` | enabled, production_eligible; 20 steps, prefetch true, up to 2 references (D:758-828, D:320); in order only on integration | main (defined) / r3-integration (ordered first) | D:720-828, I:dev.yaml:1538 |
| 3.8 | Qwen capacity-one 2048 listener | optional-default-on | `editor.local_services.qwen-image-2048.concurrency_mode: capacity_one` | capacity_one, batch 1 (D:967-998); never in `ordered_service_ids` (refused) | main | C:1844, R:259 |
| 3.9 | Qwen condition size policy | choice | `qwen_image.condition_size_policy` and route `prompt_contract.condition_size_policy` runtime_default / match_output / match_condition | runtime_default (I:dev.yaml:313, 745); src default runtime_default (I:config.py:1590); B diagnostic only, A/B run not done | r3-integration | I:config.py:1590, DI:182-183 (166) |
| 3.10 | Qwen prompt projection and reference tags | choice | Images Edit binding `prompt_projection` and `reference_tag_style` qwen_angle / picture_n | `qwen_image_indexed_v1` + `qwen_angle`, provisional until A5 A/B (I:dev.yaml:303-304); `reference_tag_style` src default null, required for Qwen (I:config.py:2641, 2783) | r3-integration | I:dev.yaml:301-304 |
| 3.11 | Route data boundary | choice | Images Edit binding `data_boundary` self_hosted / third_party (no default; third_party is evaluation-only and needs `allow_cloud`) | self_hosted on all dev routes (D:196) | main | R:304, C:4891 |
| 3.12 | Route capability evidence binding | required-invariant | `capability_evidence_path/_sha256`, `http_evidence_*`; stale evidence blocks start and composition | bound under `runs/r2-final/...` (D:227-228, D:1036-1037) | main | R:285, R:334 |
| 3.13 | Mask encoding and extension fields | choice | binding `mask_encoding` openai_alpha / binary / none; `extension_fields` subset of seed, strength | openai_alpha + [seed] (SDXL, FLUX); none + [seed] (Qwen) (D:203-204, 299-300) | main | D:203-204, R:257 |
| 3.14 | Reference limits per route | mandatory-config | binding `max_reference_images`; listener `reference_hard_limit`, `reference_evaluation_enabled` | SDXL 0, FLUX 0, Qwen 2 (D:212, 267, 320); listener FLUX 0 / Qwen 2 (D:660-661, 811) | main | C:2562, D:320 |
| 3.15 | Served Images Edit endpoint | optional-default-on | `editor.local*.images_edit` (null disables) | enabled on dev listeners (D:558-560) | main | C:1840, R:257 |
| 3.16 | Source geometry envelope | optional-default-on | `source_min_side`, `source_max_side`, `source_max_pixels`, `source_size_multiple` | 64 / 1536 / 1,572,864 / 8, 16, 32 by route (D:500-503, 636-639, 780-781); H SDXL 2048 / 4,194,304 (H:272-273); src defaults C:1777-1782 | main | C:1777-1782 |
| 3.17 | Editor concurrency and batching | optional-default-on | `max_queue_depth`, `max_batch_size`, `max_concurrent_requests`, `batch_window_milliseconds` | 16 / 2 / 2 / 100 ms SDXL+FLUX (D:532-537, 668-675), 500 ms Qwen (D:824); H 64 / 4 / 16 / 10 ms (H:303-306); src C:1816-1819 | main | C:1816-1819 |
| 3.18 | Editor deadlines | mandatory-config | `request_deadline_seconds`, `worker_startup_timeout_seconds` | 300 s / 180 s SDXL+FLUX; 900 s / 180 s Qwen (D:538-539, 827-828); startup null for external | main | R:132 |
| 3.19 | Editor RAM and VRAM admission | mandatory-config | B3: `resources` (`gpu_vram_budget_bytes`, `gpu_reserve_bytes`, `ram_budget_bytes`, `cpu_threads`, `share`, `cap`, `lifecycle`) + `gpu_lease`, `resource_probe_timeout_seconds`; the pre-B3 minimums and fractions are refused by name | per profile ([configs/README.md](../../configs/README.md)); no src default; admission refuses, never clamps | main | C:`EDITOR_REMOVED_RESOURCE_KEYS` |
| 3.20 | WeeLLM VRAM/RAM budgets and prefetch | optional-default-on | B3: `resources.gpu_vram_budget_bytes` (excludes the reserve), `resources.gpu_reserve_bytes`, `resources.ram_budget_bytes`, `weellm_prefetch` | dev FLUX 5 GiB / 1 GiB / 16 GiB (pre-B3 6.0 / 1.0 / 16.0 GB, bit-identical WeeLLM arguments); prefetch false (FLUX), true (Qwen); budget change needs requalification | main | `resources.weellm_budget_gb` |
| 3.21 | WeeLLM runtime pin | required-invariant | `weellm_revision`, route `runtime_revision` | `de0fa799` on main (C:228); `f9330d1` on integration (I:dev.yaml:243, 298) | main / r3-integration | C:228, R:305 |
| 3.22 | Diffusers CPU offload | choice | `enable_model_cpu_offload` (refused true on FLUX and Qwen) | SDXL true (D:508), FLUX/Qwen false (D:644, 787); src false (C:1787) | main | R:275 |
| 3.23 | Gemini cloud editor adapter | optional-default-off | `editor.gemini.enabled` (block must be declared; route needs `policy.allow_cloud`) | enabled true in dev (D:450) but no Gemini route is defined or ordered in dev; src default true (C:1507) | main | C:1507, C:1531, C:4967-4973, E:19 |
| 3.24 | Gemini identity and limits | required-invariant | `editor.gemini.{model,output_resolution,transport_retries}`; `max_calls_per_run` (at least 1, required profile value; storage-bound 2^63-1) | gemini-3.1-flash-lite-image, 1024, 0, 5 (D:451-463); `Literal` on the identity fields in C:1508-1522 | main | C:1508-1522 |
| 3.25 | Gemini references advertised | optional-default-off | `editor.gemini.max_reference_images` (4) plus D2 evidence pair on the route | ceiling 4 (D:457), advertised 0 until a bound D2 report | main | R:3, E:19 |
| 3.26 | External OpenAI Images Edit editor | optional-default-off | `editor.openai_images` / `openai_images_routes` | null (D:180) | main | D:180, R:299-335 |
| 3.28 | Qwen-Image-2.1 text-to-image generation; FLUX.2 as the target editor (variant for H200 pending research) | choice | no key yet | not implemented | planned (decision 185) | DI:201 |
| 3.27 | Editor listener HTTP qualification | optional-default-off | route `http_qualification` (output dir under `runs/`, bounds) | declared for FLUX and Qwen routes (D:1038-1042, 1070-1074) | main | R:116 |

### 4. Preservation and `deterministic_composite`

| # | Feature | Class | Key path(s) | Default (where) | Status | Evidence |
|---|---|---|---|---|---|---|
| 4.1 | Per-route preservation strategy | choice | `correction.preservation.<route>.strategy` native_only / deterministic_composite; ordered routes may mix (R-025) | dev: composite for sdxl, native_only for flux and qwen (R-024) (D:1487, 1501, 1515; I:dev.yaml:1578-1606); H: native_only (H:651); no src default | main | C:4295, R:157 |
| 4.2 | Composite seam and cost bounds | mandatory-config | `inner_feather_px`, `png_compress_level`, `max_feather_pixel_passes` (null for native_only) | 0 / 6 / 1,073,741,824 (D:1488-1490) | main | C:4296-4298 |
| 4.3 | Candidate colour declaration | mandatory-config | `candidate_color_metadata` untagged / undeclared (null for native_only) | untagged (D:1495) | main | C:4299, R:148 |
| 4.4 | Mask dilation and downscale | optional-default-off | `mask_dilation_px`, `max_resolution` (need composite) | 0 / null (D:1498-1499); src defaults C:4300-4301 | main | C:4300-4301, DI:30-35 |
| 4.5 | Raw candidate kept, zero outside-mask mismatch, visible provenance | required-invariant | composite provenance; `policy.generated_region_reinsert`, `policy.reference_asset_paste` | `StrictBool`, false; `refuse_pixel_integrity_bypass` refuses true for both flags | main | `PolicySettings.refuse_pixel_integrity_bypass`, `CorrectionPolicy.refuse_pixel_integrity_bypass`, E:518-524 |
| 4.6 | Technical verification thresholds | mandatory-config | `correction.technical_verification.<route>.{max_candidate_bytes,max_image_pixels,max_outside_support_change_ratio,max_protected_change_ratio,pixel_change_threshold}` | 33,554,432 / 67,108,864 / 0.02 / 0.0 / 0 (D:1449-1471) | main | C:4231-4237 |
| 4.7 | Preservation policy | choice | `policy.preservation_mode` pixel_exact / semantic | pixel_exact (D:1373); src default pixel_exact (C:4037) | main | C:4037 |
| 4.8 | Global edit, pose, layout permissions | optional-default-off | `policy.{allow_global_edit,allow_pose_change,allow_layout_change}` | false (D:1369-1371); src false (C:4033-4035) | main | C:4033-4035 |
| 4.9 | Same-size output | optional-default-on | `policy.require_same_size` | true (D:1374); src true (C:4038) | main | C:4038 |
| 4.10 | Support-preview envelope | mandatory-config | `correction.support_preview.{envelope_dilation_px,max_envelope_fraction,max_plural_candidates,preview_max_side}` | 8 / 0.4 / 128 / 256 (D5: plural bound is the SAM ceiling) | main | C:4342-4346 |
| 4.11 | Reviewed relation envelope | choice | `correction.support_preview.relation_envelope_mode` disabled / reviewed_hull | disabled (I:dev.yaml:1482); no src default | r3-integration | I:config.py:4693 |
| 4.12 | Preservation report mode `off` / `report` / `gate` | optional-default-off | per-route mode (key name not yet defined); `gate` refused until calibrated | default `off` (decision 184a) | planned (not implemented) | DI:200, ST:298 |
| 4.13 | Same physical instance across counted removals | mandatory-config | `correction.support_preview.same_instance_min_overlap` (0 < v <= 1): intersection over the smaller mask at which two removals' selected SAM instances are one instance (`count_removal_shared_instance`) | 0.5 in every correction profile (provisional, uncalibrated); no src default | r3-count-same-target | `config.py` `SupportPreviewSettings` |

### 5. Reference and knowledge platform, embeddings, automatic retrieval

| # | Feature | Class | Key path(s) | Default (where) | Status | Evidence |
|---|---|---|---|---|---|---|
| 5.1 | Knowledge service present | optional-default-on | `knowledge.enabled` | true (D:1204, H:402) | main | D:1204 |
| 5.2 | Index, retrieval and bundle feature flags move together | mandatory-config | `knowledge.api.{enable_index,enable_retrieval,enable_bundles,enable_audit_history}` | all true (D:1363-1366) | main | R:88 |
| 5.3 | Asset-region and conflict curation flags | optional-default-on | `knowledge.api.{enable_asset_regions,enable_conflicts}` | true (D:1354-1355) | main | see U2 (R:88 says they stay false) |
| 5.4 | Store, import and media limits | mandatory-config | `knowledge.store.*`, `knowledge.import_limits.*` | SQLite + blob root under `./data/knowledge`; JSONL 64 MiB; PNG/JPEG/WebP/text/JSON (D:1205-1230) | main | C:3457-3488 |
| 5.5 | Embedding provider | choice | `knowledge.embedding.provider` managed_local / openai_embeddings | managed_local (D:1232) | main | C:3492 |
| 5.6 | Embedding family (Qwen3 or EmbeddingGemma 2) | choice | `knowledge.embedding.family` qwen3_embedding / embeddinggemma2 | qwen3_embedding in every tracked profile (I:dev.yaml:1284); no src default; Gemma example is a separate standalone profile | r3-integration | I:config.py:3622, I:services/embedding-gemma2.example.yaml:62, DI:196 (180b) |
| 5.7 | Embedding model, dimensions, prompts, modalities | mandatory-config | `model`, `dimensions`, `instruction`, `query_prompt_name`, `document_prompt_name`, `modalities`, image limits | Qwen3-Embedding-0.6B, 1024, text only (D:1233-1235; I:dev.yaml:1286-1295); Gemma 768, SearchQuery/Document, text+image (I:gemma example:65-75) | r3-integration | I:config.py:3623-3640 |
| 5.8 | E3 live comparison (Qwen versus Gemma) | optional-default-off | evaluation harness on branch; no product key | measured run 6; every fitted threshold `weak_separation`; default switch left to the user | branch-accepted-unmerged (`r3-a2-digest-v2-20261007`) | ST:290-291 |
| 5.9 | Embedding resources and lifecycle | mandatory-config | `worker_count`, `max_ram_bytes`, `max_vram_bytes_per_worker`, `batch_window_seconds`, `idle_timeout_seconds`, `unload_when_idle`, `device_ids` | 1 / 8 GiB / 6 GiB / 0.01 s / 0 / true / [CUDA0] (D:1246-1260) | main | C:3510-3518, D:1246-1260 |
| 5.10 | Embedding service listener | mandatory-config | `knowledge.embedding_service.*` | enabled, 127.0.0.1:8093, default input kind `query`, TLS none (D:1279-1302) | main | C:3696-3714 |
| 5.11 | Hybrid index weights | mandatory-config | `knowledge.index.{lexical_weight,dense_weight,candidate_limit,per_requirement_limit,build_timeout_seconds}` | 0.45 / 0.55 / 20 / 20 / 1800 s (D:1305-1313) | main | C:3663-3672 |
| 5.12 | Reference bundle limits | mandatory-config | `knowledge.bundle.{max_entries,max_entries_per_requirement,cloud_projection_enabled,require_cloud_retention_permission,max_age_seconds}` | 64 / 8 / true / true / 3600 (D:1316-1321) | main | C:3689-3693 |
| 5.13 | Legacy retrieval backend block | optional-default-on | `retrieval.*` (not in dev.yaml) | local_semantic_index, cpu, `./data/knowledge.jsonl` (src only) | main | C:3937-3939, C:4641 |
| 5.14 | A2 automatic bundle | optional-default-off | `knowledge.auto_bundle.{enabled,min_dense_cosine,per_keyword_max_references,max_keywords,max_age_seconds,min_rights_validity_seconds,service_principal,blobs}` | enabled false; cosine 0.42, the user's N059 gate for VL-2B at 1024 (decision 566; recorded shortfall: false-accept upper bound 0.268 vs target 0.10, remeasured in the GPU round) (I:dev.yaml:1764-1766); H per-keyword 3, age 7200 | r3-integration | I:config.py:4117-4131, I:dev.yaml:1431 |
| 5.15 | A3 automatic reference retrieval | choice | `correction.references.mode` off / auto (absent = off) | `"off"` quoted (I:dev.yaml:1631); H identical; no src default (None) | r3-integration | I:config.py:4866, 4928 |
| 5.16 | A3 trigger | choice | `correction.references.trigger` on_vlm_mismatch / always | on_vlm_mismatch (I:dev.yaml:1632); no src default | r3-integration | I:config.py:4867, DI:173 (156) |
| 5.17 | A3 reference caps and lease | mandatory-config | `total_reference_limit`, `per_keyword_max_references`, `max_keywords`, `max_audit_reference_images`, `max_identity_reference_images`, `use_lease_ttl_seconds`, `retention_sweep_interval_seconds`, `expiry_safety_margin_seconds` | D-integration 2 / 2 / 8 / 2 / 2 / 300 / 1.0 / 1.0 (I:dev.yaml:1633-1648); H total 4 | r3-integration | I:config.py:4868-4878 |
| 5.18 | A3 plan synthesis | optional-default-off | `synthesize_mismatch_edits` (+ `mismatch_edit_operation` replace / attribute), `synthesize_absent_add` | false / replace / false (I:dev.yaml:1642-1644); ADD needs placement planning | r3-integration | I:config.py:4873-4875, 5983, DI:178 (162b, 180a) |
| 5.19 | Purge automatic reference bytes at job end, expiry or revoke | required-invariant | no key found (unverified) | decision 161e | r3-integration (A3 accepted, ST:288) | ST:87 |
| 5.20 | DINO family (DINOv2 / DINOv3) and variant selection | choice | no key yet | DINOv3 refused until gated licence and token file | planned (not implemented) | DI:197 (181) |

### 6. Precision and TF32

| # | Feature | Class | Key path(s) | Default (where) | Status | Evidence |
|---|---|---|---|---|---|---|
| 6.1 | VLM weights | required-invariant | GGUF Q2_K_XL (`required_quantization_bits` 2 or 16 literal); `weight_quantization` null / fp8 is optional (vLLM, SGLang only) | GGUF 2-bit, `weight_quantization` null (D:31-36) | main | C:771-774 |
| 6.2 | SAM dtype | choice | `segmentation.dtype` float32 / float16 / bfloat16 | bfloat16 (D:124, H:116); src bfloat16 (C:1251) | main | C:1251 |
| 6.3 | SDXL dtype | choice | `editor.local*.dtype` | float16 on dev (D:499), bfloat16 on H (H:270); src null (C:1776, must declare) | main | C:1776 |
| 6.4 | FLUX and Qwen compute dtype | choice | `editor.local_services.*.dtype` | bfloat16 only on main (validator C:2343, 2350; D:635, 774); main refuses everything else | main (bf16 only) / in-progress (bf16 or float32, float16 refused) | C:2343-2355, P:config.py diff |
| 6.5 | Embedding dtype | choice | `knowledge.embedding.dtype` float32 / float16 / bfloat16 | float16 Qwen (D:1247, decision 180c); bfloat16 Gemma (I:gemma example:96); Gemma float16 refusal is stated in ST:286 but its config enforcement is unverified | main / r3-integration | C:3669-3670, ST:286, DI:196 |
| 6.6 | TF32 control | optional-default-off | `allow_tf32` on SAM, editors, managed embedding; external providers refuse it | false (P:config.py:1280, 1820, 3672); main has no TF32 setting (grep of `src` found nothing) | in-progress (`r3-prec-20261008`, committed HEAD only, Sol and Claude reviews FAIL) | P:config.py:1280, 1820, 3672, ST:293 |
| 6.7 | SDXL weight variant and manifest digest | mandatory-config on PREC | `weights_variant` fp16 / none, `artifact_manifest_sha256` | fp16 + digest (P:dev.yaml:514-515); null for FLUX/Qwen | in-progress | P:config.py:1821-1822 |
| 6.8 | DINO precision | choice | no key yet; preferred bfloat16 with float32 selectable | planned from decision 179 and N064 | planned (not implemented) | DI:195, ST:287 |
| 6.9 | Qwen per-runtime quantization of other formats (FP8 etc.) | optional-default-off | not enabled in any tracked local profile | N064 matrix only | planned (documentation) | docs/note/README.md N064 row |

### 7. Resource admission, GPU scheduling, concurrency, lifecycle

| # | Feature | Class | Key path(s) | Default (where) | Status | Evidence |
|---|---|---|---|---|---|---|
| 7.1 | Unload when idle, no warm pool | required-invariant | `resource_residency`, `idle_grace_seconds`, `allow_warm_pool` | `Literal` unload_when_idle / 0 / false | main | C:4058-4060, R:110 |
| 7.2 | Dynamic queue scheduler | required-invariant | none (safety-bound in source; `execution.strategy` removed by R3-CONFIG-EFFECT-FOLLOWUP) | always the dynamic queue | main | `ExecutionSettings` comment |
| 7.3 | GPU topology | optional-default-on | `execution.{gpu_ids,max_gpu_workers}` (must agree; the GPU count is the number of IDs, `gpu_count` removed) | [0] / 1 / 1 (D:1379-1381); src same (C:4052-4054) | main | C:4072-4079 |
| 7.4 | Execution concurrency | optional-default-on | `execution.max_concurrent_requests` | D 2 (D:1382), H 16 (H:570); src 1 (C:4055) | main | C:4055 |
| 7.5 | GPU sharing | choice | `gpu_sharing.mode` host_lease / dedicated (+ lease dir, timeout, host service set); required on SAM, editors, managed VLM and embedding | host_lease, `./.tmp/gpu-leases`; timeouts SAM 60, editors 120, VLM 60, embedding 30 s (D:104-109, 152-156, 551-555, 1274-1278); dedicated needs a standalone profile | main | C:432-440, R:226-228 |
| 7.6 | Correction job concurrency | mandatory-config | `correction.service.max_concurrent_jobs`; waiting jobs: `correction.service.queue` ([configs](../../configs/README.md), no count limit, decision 1205) | D 2, H 16 | main | C:4110-4111 |
| 7.7 | Correction deadlines | mandatory-config | `correction.service.{job,planning,reference,support,candidate,cleanup}_timeout_seconds` | D 2400 / 240 / 120 / 300 / 900 / 20 (D:1428-1433); integration 4500 and 1400 (I:dev.yaml:1516, 1520); H 4800 / 600 / 300 / 600 / 1800 / 30 | main / r3-integration | C:4112-4117, R:132 |
| 7.8 | Job store | mandatory-config | `correction.store.{database_path,artifact_root,busy_timeout_ms,max_transaction_records,max_recovery_jobs,retention_seconds}`; restart recovery settles interrupted jobs fail-closed (safety-bound in source, the old `recovery_policy` key is refused) | ./data/correction/jobs.sqlite3, 5000 ms, 100, 1000, 604800 s (D:1434-1441) | main | C:4189-4196 |
| 7.9 | Store handoff retry | mandatory-config | `correction.store.{handoff_max_attempts,handoff_retry_backoff_seconds}` | 3 / 0.05 (I:dev.yaml:1530-1531) | r3-integration | I:config.py:4529 |
| 7.10 | SQLite driver and minimum version | choice | `sqlite_driver` stdlib / pysqlite3, `sqlite_minimum_version`, `sqlite_accepted_risk` on planner, diagnostic, knowledge store, correction store | pysqlite3 / 3.51.3 / null (Q:dev.yaml diff); no src default | branch-accepted-unmerged (part 1; wiring waits for A3 merge) | Q:config.py:3436-3441, ST:291 |
| 7.11 | Listener bind, remote bind, TLS and key | mandatory-config | `service.{bind_host,port,allow_remote_bind,tls.mode,inbound_api_key_file}`; rule: non-loopback bind needs TLS service mode and a key | 127.0.0.1, remote false, tls none, key null (D:159-173) | main | R:191-200 |
| 7.12 | Outbound CA bundle | mandatory-config | `tls_ca_bundle_file` on every outbound binding | null for loopback HTTP (D:26, 114, 193); HTTPS loopback needs a bundle | main | R:234-238 |
| 7.13 | One key file per listener | required-invariant | `service_api_key_file`, `inbound_api_key_file` uniqueness | load-time check | main | R:240-242 |
| 7.14 | Bounded transport retries | required-invariant | `transport_retries` | `Literal[0]` on VLM, Gemini editor, fallback | main | C:829, C:1522, C:3283 |
| 7.15 | Development actor identities | optional-default-on | `knowledge.api.development_actor_id`, `correction.service.development_actor_id` | local-curator, local-developer in dev; null in H (D:1328, 1404; H:592) | main | D:1328, 1404 |

### 8. Storage, paths, artifacts, downloads

| # | Feature | Class | Key path(s) | Default (where) | Status | Evidence |
|---|---|---|---|---|---|---|
| 8.1 | Everything under the project root | required-invariant | none (the loader's root; `paths.project_root` removed by R3-CONFIG-EFFECT-FOLLOWUP); all configured paths validated after link resolution | the project root | main | R:94 |
| 8.2 | Root directories | optional-default-on | `paths.{cache_root,temp_root,output_root}` (`model_root`, `wheelhouse_root`, `build_root`, `secret_root` had no reader and were removed; secrets stay `.secrets/<file>`) | ./.cache ./.tmp ./runs | main | `PathSettings` |
| 8.3 | Download permission | optional-default-off in source, set true in tracked profiles | `model_setup.{download_missing,allow_network}`; `model_setup: null` refuses acquisition; a download still needs `--download` | true / true in D (D:14-15) and H (H:5-6); src false / false (C:553-554) | main | C:553-554, R:104, R:233 |
| 8.4 | Local-only inference | required-invariant | none: safety-bound in source: the loaders hard-wire `local_files_only=True` (`sam3_adapter.py:155`, `editor_safetensors.py:530,934`, `local_editor.py:532`, `qwen21_component_mapping.py:356`); `config.OFFLINE_ARTIFACT_LOADING` is the digest/CLI record (`managed_service_server.py:644`, `cli.py:944`); the old `local_files_only`, `offline_only_startup` and `model_setup.inference_local_only` keys are refused | true | main | loader sites listed |
| 8.5 | Hugging Face token path | optional-default-on | `model_setup.hf_token_file` | `./.secrets/huggingface.token` (D:17; src C:556); public downloads stay anonymous | main | C:556, R:100 |
| 8.6 | Bootstrap lock bounds | mandatory-config | `model_setup.{bootstrap_stale_lock_seconds,bootstrap_lock_timeout_seconds}` | 3600 / 30 (D:18-19) | main | C:560, C:563 |
| 8.7 | Artifact identity check (repo, revision, file, size, hash, platform manifest) | required-invariant | `configs/artifacts/*.json` plus pinned revision keys | no silent substitution | main | R:98, R:34 |
| 8.8 | Secrets only under `.secrets/` | required-invariant | `*_api_key_file`, `hf_token_file` paths | never values in config | main | R:5, R:100 |
| 8.9 | Evidence reports under `runs/` | required-invariant | evidence path keys must be inside `runs/` (or `configs/`) | path validation | main | R:334 |
| 8.10 | Save run artifacts | required-invariant | none (durable correction always retains artifacts; `execution.save_artifacts` removed by R3-CONFIG-EFFECT-FOLLOWUP) | always | main | `ExecutionSettings` comment |
| 8.11 | Retention | mandatory-config | `correction.store.retention_seconds`, `vision.reasoning_evidence.retention_seconds`, `knowledge.bundle.max_age_seconds` | 604800 / 604800 / 3600 | main | D:81, 1440, 1321 |
| 8.12 | Per-run scratch and embedding cache | optional-default-on | `knowledge.embedding.{cache_path,temp_path}` | ./.cache/embeddings, ./.tmp/embeddings (D:1258-1259) | main | D:1258-1259 |
| 8.13 | R3-E2E data location | optional-default-off | `data/private/r3-e2e/` ignored directory (decision 182) | not created by code | planned (not implemented) | DI:198 |

### 9. Cloud spend and authorization

| # | Feature | Class | Key path(s) | Default (where) | Status | Evidence |
|---|---|---|---|---|---|---|
| 9.1 | Deployment cloud consent | optional-default-off | `policy.allow_cloud` (needed by Gemini editor route, Gemini planner fallback, VLM diagnostic, any enabled third-party Images Edit route) | false (D:1368); src false (C:4032) | main | C:4891, 4972, 5205, 5217 |
| 9.2 | Gemini image-edit call ceiling | mandatory-config | `editor.gemini.max_calls_per_run` (at least 1; storage-bound 2^63-1, no source cap; decisions 314(1), 315) | 5 (D:455) | main | C:1512, R:112 |
| 9.3 | Cloud budget block | mandatory-config | `correction.cloud_budget.{max_planner_logical_calls,max_editor_logical_calls}` (required `StrictInt` at least 1; decision 322; the runtime and routes refuse a value above 1 with `CloudLogicalCallCapabilityError`); an ambiguous outcome is never retried (safety-bound in source, the old `retry_ambiguous_outcomes` key is refused) | 1, 1 | main | C:4333-4336 |
| 9.4 | Safe transport attempts | mandatory-config | `correction.cloud_budget.max_safe_transport_attempts` (1-3) | 3 (D:1531, H:663); the D2 staging profile uses 1 (R:3) | main | C:4335 |
| 9.5 | Diagnostic paid-call ceiling | mandatory-config | `vlm_diagnostic.max_paid_calls` (at least 1; storage-bound 2^63-1) | 25 (D:1187) | main | DI:62-63 (decisions 47-48) |
| 9.6 | Cloud projection of reference bundles | mandatory-config | `knowledge.bundle.{cloud_projection_enabled,require_cloud_retention_permission}` | true / true (D:1319-1320); meaning for a profile with `allow_cloud:false` unverified | main | C:3687-3693 |
| 9.7 | Third-party Images Edit is evaluation-only | required-invariant | route `data_boundary: third_party` | user-confirmed invariant | main | R:304 |
| 9.8 | Qwen versus Gemini planner comparison on R3-E2E | optional-default-off | evaluation rule, no config key: at most 40 successful Gemini calls | decision 184c | planned (not implemented) | DI:200, ST:298 |

### 10. Evaluation and qualification tooling

| # | Feature | Class | Key path(s) | Default (where) | Status | Evidence |
|---|---|---|---|---|---|---|
| 10.1 | Live qualification commands (`flux2-*`, `qwen21-*`, HTTP qualifiers) | optional-default-off | CLI only; `--confirm-live` required for HTTP qualification | not run unless invoked | main | R:116, R:285 |
| 10.2 | Evidence composition check at load | required-invariant | stale or missing route evidence fails closed | automatic | main | R:285, ST:219 |
| 10.3 | Ignored local evaluation profiles | optional-default-off | `configs/evaluation/*.local.yaml` (enable diagnostic arm only here) | not tracked | main | R:76 |
| 10.4 | Standalone loopback test credentials (B3) | optional-default-off | `loopback_test_security` | null in all examples | main | R:180-189, C:4626 |
| 10.5 | WP8 editor comparison harness | optional-default-off | `scripts/wp8_editor_comparison.py`, reviewed-plan lane | accepted in CPU scope; live partial | main | docs/architecture.md:5 |
| 10.6 | N4 DINOv2 preservation pilot and N3 drift metric | optional-default-off | archive-only CPU/GPU pilot, no product key; no cutoff promoted | diagnostics only (36 rows) | branch-accepted-unmerged (`r3-bounded-drift-20261006`, not an ancestor of integration) | ST:292, DI:186 |
| 10.7 | R3-E2E set (40-60 prompts, open-licence references) | optional-default-off | `data/private/r3-e2e/`; collector and generation scripts | not built | planned (not implemented) | DI:198 |
| 10.8 | Preservation label round (about 30 bad rows per route) | optional-default-off | pre-registered thresholds | not run | planned (not implemented) | ST:298 |

## Row counts

Computed over the tables above (list below is the same counting rule: each numbered row once).

| Class | Rows |
|---|---|
| mandatory-config | 37 |
| required-invariant | 25 |
| optional-default-on | 25 |
| optional-default-off | 29 |
| choice | 29 |

## Decisions the user may want to change

Material defaults (cost, quality, resources, cloud use) that are source defaults, or that no user decision in `tasks/DECISIONS_INDEX.md` sets explicitly. Candidates for one review; nothing is changed by this note.

| # | Default | Where | Why it may need a look |
|---|---|---|---|
| a | `model_setup.download_missing: true`, `allow_network: true` in dev and H200; source default is false | D:14-15, H:5-6, C:553-554 | Permits bootstrap download in tracked profiles; no decision found that sets this for dev (decision 160b covers only the Gemma model). A download still needs `--download` (R:104). |
| b | Candidate order and budgets with Qwen first: `max_edit_rounds` 3, candidate 1400 s, job 4500 s (about 75 min worst case) | I:dev.yaml:1468, 1516, 1520, 1538 | Order was decided (DI:185, 169a); the cost values are PM decisions covered only by the blanket approval DI:191 (175c). |
| c | `deterministic_composite` for all three dev routes, `inner_feather_px: 0` | D:1487-1527, I:dev.yaml:1578-1606 | Decision 19 set it before N3/N4; `R` (integration diff) notes composite clipping can discard useful Qwen whole-frame regeneration. N3 outcome (DI:185) left the pipeline unchanged. |
| d | `policy.preservation_mode: pixel_exact` (also the source default) while every dev route composites | D:1373, C:4037 | Decision 153 made pixel-exact optional; the editor request is sent as `semantic` for composite routes (E:520). Wording of the default may not match intent. |
| e | `correction.review.mode: policy_selectable` | D:1444, H:632 | No decision row names it; whether candidates need human review is a quality and safety choice. |
| f | Cloud: `editor.gemini.enabled: true` (source default true), `bundle.cloud_projection_enabled: true`, `max_safe_transport_attempts: 3` | D:450, D:1319, D:1531, C:1507 | All inert while `policy.allow_cloud: false` and no Gemini route, but they are the values used the moment cloud is enabled; the D2 staging profile uses 1 (R:3). |
| g | Cloud ceilings: planner 6, diagnostic 25, Gemini image edits 5 | D:1151, D:1187, C:1512 | Planner 6 and diagnostic 25 follow decisions 43-48 (R2 allocation of 50); not re-confirmed for R3. |
| h | Embedding default Qwen3 float16 while Gemma is documented as recommended and ranked better on the same-agent synthetic set | D:1233, D:1247, I:dev.yaml:1284, DI:196, ST:290-291 | The user reserved the default switch; every fitted threshold is `weak_separation`. |
| i | Precision defaults not at the stated preference of decision 179 (bfloat16): SDXL float16, embedding float16; TF32 has no setting on main | D:499, D:1247, `src` grep | Awaiting R3-PREC, which is in progress. |
| j | `auto_bundle.min_dense_cosine: 0.42` (decision 566, user-chosen; measured on the v2 run, false-accept upper bound 0.268 vs target 0.10 is a recorded shortfall, remeasured in the GPU round), A3 `trigger: on_vlm_mismatch`, A3 `mode: off` | I:dev.yaml:1766, 1631-1632 | The threshold is a profile value only (N059 section 8.1); both off-by-default flags need an explicit enable decision per deployment. |
| k | Source defaults for SAM admission/batching and the unused legacy `retrieval` block (no "must declare" validator) | C:1256-1265, C:3937-3939 | Apply silently if a profile omits them; dev.yaml sets SAM keys explicitly but declares no `retrieval`. |
| l | Qwen listener `weellm_prefetch: true`, FLUX false; batch window 500 ms Qwen versus 100 ms others | D:790, D:647, D:824, D:537 | Resource and latency values taken from measurements (comments D:535-536); not user-chosen. |
| m | H200 inherits `host_lease` GPU sharing for every service and SDXL-only native_only order | H:97, 145, 321, 635, 651 | Decision 41 pending until real topology is known. |

## Unverified and discrepancies

- U1 (resolved by the PM, 2026-10-08): the loader refuses `review.mode: automatic` only with a non-production ordered route (C:5080-5083); no composite rule exists in `src` (grep of `"automatic"` finds only C:4200, C:5080 and `candidate_coordinator.py:77`). `E:556-560` matches the code; `R:157` is stale and needs a documentation fix.
- U2: `R:88` says asset-region and conflict flags stay false until durable records exist; `D:1354-1355` sets both true.
- U3: `P:configs/dev.yaml:513-518` repeats `allow_tf32`, `weights_variant` and `artifact_manifest_sha256` twice in the SDXL block of committed PREC HEAD. Duplicate YAML keys may be accepted silently by a plain loader; loader behaviour not checked.
- U4: Content of `configs/services/*.example.yaml` and external example files was not read; their rows rely on `R:167-178`.
- U5: Standalone service listener defaults on branch-only files (E3 harness, N4 scripts) were not read; those rows cite STATUS only.
- U6: `src` main has no `tf32` string (grep, case-insensitive); effective TF32 behaviour therefore follows library defaults, not read from source.
- U7: Request-level cloud consent (R:40 "both deployment and request cloud consent") is not mapped to a config key; unverified.
- U8: The key name and location for decision 184a (`off`/`report`/`gate`) and for DINO selection (181) do not exist yet.
- U9: EmbeddingGemma float16 refusal is stated in ST:286 as the plan; the config rule was not located in `I:config.py`.
- U10: `KnowledgeAutoBundle`/A3 residuals (ST:28-33) and the 12 source conflicts of the A3 merge do not change the keys listed, but the key set may shift after the R3 batch merge.
Update 2026-10-14 (R3-POLICY-CHOICES, decisions 319-321, 329; [task](../../tasks/archive/closed-20261231/R3_POLICY_CHOICES_TASK.md)): rows that changed class: the optional-check policy, planner chain and Gemini primary, widening permissions, the warm pool (SAM, SDXL editor, execution) and `policy.allow_partial_result` are now `mandatory-config` keys with the committed values documented in [configs](../../configs/README.md); the cell references above are not refreshed.
