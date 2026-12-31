> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pixel-Exact Preservation Strategies and Real-Raster Qualification

## Task brief

- **Task name:** PX-01 explicit `native_only` and `deterministic_composite` strategies
- **Responsible role:** Developer/AI Engineer with independent visual QA
- **Task difficulty and assigned model:** Hard; on Claude Code, Claude Opus 5.5 through `.claude/agents/opus-implementer-high.md` (the earlier GPT-6 Sol assignment applies only to a Codex host).
- **Reasoning effort and reason:** Planned `high` because exact-pixel contracts, mask geometry, provenance and leakage are safety-critical; PM confirms or revises at dispatch.
- **Objective:** Make the user-selected `pixel_exact` policy operational without hiding generative leakage or overstating native backend preservation.
- **Current status:** `PLANNING`. On 2026-09-25 the user scheduled this task as R2 WP11, after WP4 and before the WP8 three-editor comparison ([R2 task](R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md)). The existing runtime returns unsupported/review for unqualified strict edits.
- **What was already done:** The combined plan defines two explicit strategies, canonical EXIF-corrected RGBA8 source, lossless PNG final output, zero outside-mask decoded-pixel mismatch, raw/final provenance and real-raster visual review. Synchronized agent rules now state the narrow, visible deterministic-composite exception.
- **Scope and affected files:** After R1 delivery, inspect `editor_contracts.py`, support/mask assembly, editor response/candidate handling, technical verification, correction gate/coordinator, configuration/profiles, API artifacts and tests. Keep raw backend output immutable and separate. Do not alter unrelated Qwen package code in this task.
- **Expected output:** Strategy-aware request/capability/provenance contracts; source/mask/raw/final hash evidence; strict decoded-pixel comparator; explicit unsupported paths; CPU adversarial and real-image qualification matrix; visual review of seams and naturalness.
- **Acceptance criteria:** No implicit strategy fallback. `native_only` passes only for exact model/runtime/topology evidence. `deterministic_composite` changes pixels solely inside a reviewed binary support mask, preserves zero decoded-pixel mismatch outside it, and never claims the backend itself did so. Reject wrong canvas, crop/resize, missing/mismatched hashes, alpha/EXIF ambiguity and a full/global mask with no protected outside area; empty mask is a verified no-op. Real-raster cases plus independent naturalness review and cleanup are required before advertising a passing capability.
- **Constraints and security cautions:** Source pixels cannot be reinserted as hidden repair; only the explicit user-selected composite may reuse them with visible provenance. No reference-asset paste, silent edit-permission expansion or cloud fallback. Use project-local `.venv` and artifacts; never inspect real credential contents.
- **What must not be repeated:** Do not reinterpret C06 Gemini canvas failure as pass, infer `pixel_exact` from mask support or HTTP 200, or claim a CPU synthetic comparator test is real image-editor evidence.

### PM amendment for R2 WP11 dispatch (2026-09-25)

- **State:** R1 is closed and R2 WP0-WP7 are done (`b5c934e`). This task is dispatched as R2 WP11 to `.claude/agents/opus-implementer-high.md` (Claude Opus 5.5, high effort, skills config-audit, gpu-live-run and handoff-report). Independent QA follows with `opus-qa-high`.
- **User decisions to implement:**
  - `tasks/STATUS.md` item 16 (2026-09-25): a hard edge by default, plus an optional configured `inner_feather_px` band entirely inside the mask. It defaults to 0, is validated and is recorded in provenance. Outside the mask the result stays pixel-exact.
  - User decision 13 in the [R2 task](R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md), WP11 section.
  - Qwen-Image-2.1 returns to the dev production order only after this task, and only by a separate PM or user decision (`tasks/STATUS.md` item 1).
- **Strategy scope:**
  - The strategy is explicit per route (`native_only | deterministic_composite`), with no implicit fallback.
  - It applies identically to SDXL, FLUX.2 Klein and Qwen-Image-2.1. Qwen edits without a mask, so its full-image candidate is composited through the same reviewed support mask.
  - The WP7 `openai_images_edit` route must be able to declare a strategy too. Keep orchestration runtime-neutral.
  - Global edits (full mask, for example C06 relighting) are not composited. They stay on semantic preservation of the raw candidate, and requesting a composite for them is refused.
- **Evidence state:**
  - WP7 staled the FLUX HTTP and Qwen HTTP qualification reports. Durable correction through those routes cannot run until the WP12 re-qualification.
  - The SDXL and FLUX service-level evidence and `editor-serve` may still be current. Check each binding before any live run and never re-bind stale evidence.
  - For real-raster qualification:
    1. Use existing raw candidates first, such as `runs/r2-pm-e2e` (the tags-mug FLUX candidate was rejected for `outside_support_changes`).
    2. Then use fresh live `editor-serve` candidates on at least tags-mug and one umbrella case (`c07-umbrella-no-contact-source.png`) for every local editor whose serving evidence is current.
  - Record full durable-flow live runs through stale routes as `not_run`, deferred to the WP12 re-qualification or WP8.
  - Only one heavy model may be resident at a time on the 8 GB GPU. Stop every service and return the GPU to baseline after each run.
- **Visual review:** the PM views raw and final images for seams and naturalness before any capability is advertised. Put side-by-side artifacts (source, mask, raw, final, outside-mask difference map) under an ignored `runs/r2-wp11-*` directory.
- **Hash scope:** WP11 will edit `config.py` and correction files that the FLUX and Qwen HTTP evidence already hashes, which is accepted. Do not edit `editor_service.py`, `editor_process.py`, `editor_worker*.py`, `editor_contracts.py`, `flux2_*` or `qwen21_*` without stopping to report first, because they stale service-level evidence that is still current.

### Configuration impact

This task will change runtime behavior and requires a precise pre-edit amendment after R1 closure. Inventory `pixel_exact` strategy selection and per-route qualification binding; canonical output/media and EXIF/alpha handling; binary support-mask source/threshold/morphology and validation; canvas and image limits; preservation comparator behavior; retained raw/final artifact paths and sizes; candidate timeout/resource/cancellation limits; backend capability identity and strategy-specific evidence. Use `src/image_correction/config.py` plus explicit `configs/` profiles as the source of truth for user-controlled choices, and classify fixed wire/safety invariants explicitly. Every changed operational value needs a non-default override or failure test and a completed audit row. `None` is not valid for the future runtime edits.

#### Precise amendment (R2 WP11 implementer, 2026-09-25, written before the first runtime edit)

Source of truth: a new required `correction.preservation` mapping in `src/image_correction/config.py` (`CorrectionPreservationSettings`), declared explicitly in every profile that has a `correction` section: `configs/dev.yaml`, `configs/linux-h200.yaml`, the six tracked `configs/*.example.yaml` with correction, and the ignored `configs/evaluation/*.local.yaml` used for live runs. Omitting the mapping, a route entry or a key fails at load time; there is no source default.

| Setting or behavior | Schema / source of truth | Classification and rule |
|---|---|---|
| Strategy per route | `correction.preservation.<service_id>.strategy`: `native_only` or `deterministic_composite` | Configurable, required, no default. Every ordered route needs an entry; entries must name configured editor services. No fallback between strategies. |
| Inner seam band | `correction.preservation.<service_id>.inner_feather_px` | Configurable (user decision 16). Required key: an integer 0-64 for `deterministic_composite`, `null` for `native_only`. 0 is a hard edge. The upper bound is a bounded validation limit (one 3x3 erosion pass per pixel). |
| Final PNG compression | `correction.preservation.<service_id>.png_compress_level` | Configurable 0-9 for `deterministic_composite`, `null` for `native_only`. It changes only size and CPU time, never pixels (lossless). |
| Final byte and decode bounds | Reuses `correction.technical_verification.<service_id>.max_candidate_bytes` and `.max_image_pixels` | Configurable (existing values). A final PNG above the byte bound is refused. |
| Final gate thresholds | Composite finals use `pixel_change_threshold` 0 and outside/protected ratios 0.0 | Safety-bound: zero decoded-pixel mismatch outside the mask is the user's rule; the configured ratios still apply to `native_only` raw candidates. |
| Support-mask source | The reviewed support union from `support_assembly` (the same union sent as a native mask), bound by SHA-256 | Safety-bound. No threshold (the mask must already be strictly 0/255) and no morphology (dilation would widen edit permission). |
| Canonical comparison | EXIF-corrected RGBA8, decoded with the process Pillow build (version recorded) | Safety-bound. Only RGB/RGBA inputs, all alpha 255, EXIF orientation absent or 1, one frame; anything else is refused as ambiguous. |
| Output media | Lossless PNG in the source's RGB or RGBA mode | Protocol/safety-bound (user decision). |
| Global or full mask | Revised by user item 19: a GLOBAL region keeps the raw candidate with semantic preservation (no composite, no refusal); a non-global mask with no outside pixels is refused before the editor call (`composite_support_mask_full`) | Safety-bound (user decision); the full-mask refusal is a proven pre-call rejection, so the ordered policy may advance. |
| Empty mask | Verified no-op before the editor call | Safety-bound (user decision). Unreachable through `support_assembly`, which rejects empty masks, but handled explicitly. |
| Raw and final artifacts | Raw stays `raw_candidate`; the final is a new `composite_candidate` artifact in the job store (`correction.store.artifact_root`) | Configurable path (existing). The raw bytes are never modified. |
| Deadline, cancellation, resources | Runs inside the existing candidate stage (`correction.service.candidate_timeout_seconds`) with cancel and deadline checks before and after the composite | Configurable (existing). CPU-only, bounded by `max_image_pixels`; no new timeout, worker or GPU use. |
| Backend identity and evidence | `EditorCapabilities` and `PixelExactEvidence` are unchanged; `native_only` with `pixel_exact` still needs backend evidence. The composite never creates backend pixel-exact evidence; each final carries a hash-bound `deterministic_composite_v1` provenance with `editor_outside_preservation_claimed: false`. | Artifact/safety-bound. `editor_contracts.py` and the service files stay untouched. |
| Editor request mode | Under `deterministic_composite`, the editor receives `preservation_mode: semantic`; the job policy mode is still enforced on the final | Safety-bound: the editor is never asked to claim exact preservation it cannot prove. |

Initial profile values: every tracked profile starts with `native_only` (no capability is advertised) except the evaluation-only external Images Edit examples, which declare `deterministic_composite` with `inner_feather_px: 0` as the example. The PM switches dev routes after viewing the real-raster review. Superseded by user item 19 (2026-09-25): `configs/dev.yaml` sets all three local routes (`flux2-klein`, `sdxl`, `qwen-image`) to `deterministic_composite` with `inner_feather_px: 0`; the PM chooses the final feather after the review.

## Completion report

Filed by the R2 WP11 implementer (Claude Opus 5.5 through `.claude/agents/opus-implementer-high.md`, high effort) on 2026-09-25. The skills `config-audit`, `gpu-live-run` and `handoff-report` were read from `.claude/skills/*/SKILL.md`, because the Skill tool reported them as unknown. Nothing is committed.

- **Work completed.**
  - **Strategy selection.** Each route declares an explicit strategy (`correction.preservation`). The strategy is threaded through the composer, support assembly, pipeline, technical and visual verifiers, coordinator, job store, API receipt and review operator.
  - **Composite primitive.** A new pure-Pillow `deterministic_composite.py` provides canonical EXIF-corrected RGBA8, a strict binary mask, a hard edge or inner feather, hash-bound provenance and independent re-verification.
  - **Pipeline steps.**
    1. Composite pre-call check.
    2. Editor call.
    3. Raw technical verification.
    4. Composite.
    5. Final technical verification with zero tolerance.
    6. Visual check of the final.
    7. Result gate.
  - **Artifacts.** The raw candidate stays `raw_candidate`. The final is a new `composite_candidate`, linked from the hash-bound final report.
  - **Dev profile.** `configs/dev.yaml` composites all three local routes with feather 0 (user item 19). Global edits keep the raw candidate.
- **Result and evidence.**
  - **CPU tests (final run):** 3,208 passed, 17 skipped and 1 xfailed, with 85.99% coverage. The one xfail is the known editor deadline-rounding defect.
  - **Static checks:** ruff check and format, flake8, bare mypy (126 files), compileall, `cmp AGENTS.md CLAUDE.md`, `git diff --check` and `doctor` are clean. The `runs/` count did not change during the suite.
  - **`gpu_live` on tags-mug (SDXL, FLUX):**
    - Ran through the in-process production composer: SAM 3, `editor-serve`, technical, composite, final verification, and the live Qwen3.5-2B visual verifier.
    - Input was the stored reviewed authorization of job `r2-tags-mug-20260925044605`.
  - **`gpu_live` on C07 umbrella (SDXL, FLUX):** direct `editor-serve` calls, with the agent-chosen SAM query "umbrella" and the diagnostic instruction "Change the umbrella color to red."
  - **Replay:** hard-edge and 4 and 8 px feather composites of those raw candidates.
  - **Exactness:** all 12 finals have zero outside-mask mismatch on three independent measures (provenance, `verify_composite_outcome`, a per-channel Pillow count). The raw candidates changed 1,465,651 to 1,529,738 outside pixels.
  - **Determinism:** the SAM mask (34,186 px) and the seed-1729 raw candidates are byte-identical to the stored PM E2E ones. The existing-candidate replay therefore equals the fresh run.
  - **GPU:** one heavy model at a time, returning to 0 MiB between runs. Sampled peaks were SDXL 6,414 MiB, FLUX 3,558 MiB, SAM 2,214-2,430 MiB and Qwen VLM 2,340 MiB.
  - **Times:**

    | Run | Time |
    |---|---|
    | SAM (C07, cold) | 32.7 s |
    | SDXL tags-mug pipeline | 64.6 s |
    | SDXL C07 edit | 36.1 s |
    | FLUX tags-mug pipeline | 91.5 s |
    | FLUX C07 edit | 63.6 s |

  - **Outcomes:** SDXL on tags-mug was `not_completed` (the handle stayed white). FLUX on tags-mug was `needs_review/uncertain_new_issue` (red handle; every check passed).
  - **Findings note:** [N035](../docs/note/N035-deterministic-composite-real-raster-review.md).
- **Important changes and reasons.**
  - Under the composite the editor receives `semantic` mode. `editor_contracts.py` is evidence-hashed, and the editor must not claim exact preservation. The policy mode is enforced on the final.
  - The mask is never dilated or thresholded, because either would widen edit permission.
  - A global edit is not composited (item 19 supersedes this brief's earlier "refused").
  - Full-mask, canvas and ambiguous-source refusals are advanceable zero-call results. Mask-binding defects fail closed.
- **Problems, risks and remaining work.**
  - **Seams.**
    - A hard edge shows a thin ghost outline wherever the editor changes the silhouette inside the mask (SDXL mug handle).
    - A feather blends source color into the band, which leaves halos on recolors.
    - The composite also discards the editor's plausible effects outside the mask, such as the red reflections in FLUX's C07 output.
    - PM and user visual review of `runs/r2-wp11-live/review/*/sheet-seam-crops.png` is pending, and no capability is advertised yet.
  - **Qwen-Image-2.1 is `not_run`:** its qualified `source_max_pixels` is 1,048,576, below the 1536x1024 fixtures.
  - **Durable `correction-serve` through the composite is `not_run`:** FLUX and Qwen until WP12 re-qualifies their HTTP reports, and SDXL and FLUX with WP8.
  - **The Qwen 2B visual verifier is not a reliable quality judge.** In the SDXL run it described the source handle as black.
  - **No Linux or H200 run exists.**
  - **PM decisions pending user review (item 18):**
    1. An empty mask is a no-op that pauses the job in `needs_review` instead of advancing. After QA it has its own reason, `candidate_support_mask_empty`.
    2. Superseded by QA fix P3-1: the support mask is now stored as a `support_mask` artifact.
    3. Composite routes do not yet require a bound review-evidence file to be production-eligible. After QA, `review.mode: automatic` is refused for composite routes until such evidence exists.
- **Stale evidence** (from the implementation-file hash lists):
  - `flux2_private_http.IMPLEMENTATION_FILES` and `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` contain `config.py`, `correction_composition.py` and `candidate_coordinator.py`, which WP11 changed. Both were already stale from WP7, and WP12 must re-run them after WP11 lands.
  - These lists contain no changed file and stay current: `qwen21` `BASE_`/`SERVICE_IMPLEMENTATION_FILES`, `embedding_live_smoke`, the SDXL `editor_smoke`/`editor_concurrency_smoke` cores and the FLUX service evidence.
  - Confirmed live: the SDXL durable route and the FLUX and Qwen service capabilities load. No evidence was rebound or regenerated.

#### Independent-QA fixes (2026-09-25)

Independent QA (Opus, agent review under user delegation) returned APPROVE WITH FIXES with no P0 or P1. The PM applied the conservative fix for each item under the user's away policy (`tasks/STATUS.md` item 18). Details are in `implementation-notes.md`, "R2 WP11 independent-QA fixes".

- **P2-1, 16-bit PNG:** Pillow 12.3.0 silently reads a 16-bit PNG as 8-bit. `canonical_rgba8` now reads the IHDR bit depth and refuses any PNG source or candidate whose depth is not 8 (`composite_source_pixel_format_unsupported`, `composite_candidate_pixel_format_unsupported`).
- **P3-1, stored mask:** the exact support mask is stored as a `support_mask` artifact, linked from the final report and bound in the provenance. `verify_stored_composite` re-verifies a stored composite from stored artifacts alone.
- **P3-2, automatic review:** refused at load while any ordered route composites. PM decision pending user review.
- **P3-3, empty mask:** its own job reason, `candidate_support_mask_empty`. PM decision pending user review.
- **P3-4, mixed strategies:** an `ordered_service_ids` list that mixes strategies is refused at load. PM decision pending user review.
- **P3-5, colour metadata:** the final carries the source's ICC, `gAMA`, `cHRM` and `sRGB`. A candidate with a different colour signature is refused (`composite_candidate_color_mismatch`). A PNG with ambiguous colour metadata is refused (`*_color_ambiguous`). Provenance binds `color_chunks` and `color_signature_sha256`.
- **P3-6, cost and cancellation:**
  - Cancellation and the deadline are checked before every feather pass and between composite steps.
  - Measured on this host: about 17.4 ns per pixel per pass, and 963 MiB peak RSS at 16 MP, independent of the feather. QA measured about 1.1 GB, 2.9 s at feather 0 and 40.5 s at feather 64 for 16 MP.
  - A new required `max_feather_pixel_passes` bounds `inner_feather_px × max_image_pixels`. The profiles use 2^30, which admits feather ≤ 16 at 67,108,864 px.
  - The band is now computed once per composite.
- **P3-8, candidate binding:** `record_candidate` checks the job, kind and SHA-256 of the composite and mask artifacts, as it does for the raw artifact.
- **P3-7, settings hash:** the new required `correction.preservation` block, including `max_feather_pixel_passes`, changes the full-settings hash. Existing reviewed authorizations, support evidence and R1 manifests are therefore stale, including job `r2-tags-mug-20260925044605`. This is the expected fail-closed behaviour; they must be re-reviewed under the new profile.
- **Live evidence scope:** the `runs/r2-wp11-live/` provenance predates the colour fields and is historical. The fixtures are 8-bit with no colour chunks, so the pixels are unchanged (N035).
- **Other test adjusted:** two tests in `tests/unit/test_private_flux_evaluation.py` set dev `review.mode: automatic`. They now switch the ordered dev routes to `native_only` first, so they keep checking FLUX route selection and the evaluation-only refusal under the new automatic-review rule.
- **Gates after the fixes (CPU only):**
  - Full pytest with coverage: 3,238 passed, 17 skipped and 1 xfailed (the known editor deadline-rounding defect), with 86.03% coverage (required 85%).
  - ruff check and `ruff format --check` (286 files) are clean, and so are flake8 on src and tests, bare mypy (126 source files), compileall on src, tests and scripts, `cmp AGENTS.md CLAUDE.md` and `git diff --check`.
  - `doctor` passes for `dev.yaml`, `linux-h200.yaml`, `external-sglang-qwen-image-2-1.example.yaml` and `r1-white-mug-e2e.example.yaml`.
  - The `runs/` count stayed at 161, and no Python process was left running.
  - No live GPU run was repeated for the fixes.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Strategy per route | `correction.preservation.<route>.strategy` | Literal `native_only`/`deterministic_composite`, required. Routes must equal the `technical_verification` routes; a missing block, route or key fails. | `dev.yaml` 3x composite; the three external Images Edit examples composite; `linux-h200.yaml`, the four R1 examples and the local evaluation profiles `native_only` | `test_config_preservation.py`: `test_a_route_can_be_switched_back_to_native_only_by_configuration`, `test_invalid_route_strategy_settings_fail`, `test_every_strategy_key_is_required`, `test_preservation_block_and_route_entries_are_mandatory`, `test_composite_profiles_name_every_route_explicitly`, `test_native_profiles_stay_native_only` | configurable |
| Inner seam band | `correction.preservation.<route>.inner_feather_px` | StrictInt 0-64 for a composite, `null` for `native_only` (bool and float rejected) | `dev.yaml` 0; review variants 4 and 8 (N035) | `test_non_default_feather_and_compression_reach_the_route_strategy` (8); invalid 65/-1/True/1.0/None; `test_inner_feather_is_recorded_and_stays_inside_the_mask`; `test_inner_feather_band_stays_inside_the_mask` | configurable |
| Feather upper bound 64 | `MAX_INNER_FEATHER_PX` | Bounded validation limit (one 3x3 erosion pass per pixel) | n/a | `test_band_weights_ramp_and_do_not_treat_the_canvas_border_as_a_seam` (65 refused) | safety-bound |
| Final PNG compression | `correction.preservation.<route>.png_compress_level` | StrictInt 0-9 (zlib range) for a composite, `null` for `native_only`; lossless at every level | `dev.yaml` 6 | Override to 9 in `test_non_default_feather_and_compression_reach_the_route_strategy`; 10 refused | configurable |
| Final byte and decode bounds | Reuses `correction.technical_verification.<route>.max_candidate_bytes` and `.max_image_pixels` | The profile guard requires the strategy bounds to equal them; an oversize final or source is refused | every composite profile | `test_pixel_bound_and_final_byte_bound_refuse`, `test_technical_verifier_and_profile_guard_the_composite_contract`, config equality assertion | configurable |
| Final gate thresholds (change threshold 0, outside ratio 0.0) | none; fixed in `PipelineTechnicalVerifier._verify_composite_final` | Zero decoded-pixel mismatch outside the mask (user rule) | n/a | `test_final_verification_failures_keep_only_raw_evidence`, `test_reverification_detects_a_tampered_or_forged_final` | safety-bound |
| Support-mask source, binary values, no morphology | Reviewed support union from `support_assembly`, SHA-256 bound | Strict 0/255, same canvas, PNG; must equal the native mask the editor received | n/a | `test_non_binary_wrong_canvas_or_lossy_masks_refuse`, `test_empty_missing_and_mismatched_masks_stop_before_the_editor` | safety-bound |
| Canonical comparison and decoder allowlist | `_CANONICAL_MODES` RGB/RGBA; `_DECODABLE_FORMATS` PNG/JPEG/WEBP; EXIF tag 0x0112 | Alpha must be 255, orientation absent or 1, one frame; the Pillow version is recorded | n/a | `test_ambiguous_sources_and_candidates_refuse`, `test_identity_exif_orientation_is_accepted`, `test_jpeg_source_and_rgba_source_are_compared_on_canonical_rgba8` | safety-bound |
| Final media: lossless PNG in the source mode | Provenance `final_media_type` `image/png` | Literal in provenance and in the `CompositeRecord` validator | n/a | `test_hard_edge_takes_candidate_inside_and_source_outside_exactly`, `test_result_and_record_validators_bind_the_composite` | protocol-bound |
| Provenance schema and no-claim flag | `deterministic_composite_v1`, `editor_outside_preservation_claimed: Literal[False]`, zero-mismatch Literals | Pydantic literals and a count-consistency validator | n/a | `test_provenance_rejects_inconsistent_counts_and_editor_claims` | protocol-bound |
| Global edit keeps the raw candidate | Plan GLOBAL region on a composite route | No composite and no refusal; semantic preservation (item 19) | `dev.yaml` | `test_global_edit_keeps_the_raw_candidate_on_a_composite_route` | safety-bound |
| Full-mask refusal, advanceable | `composite_support_mask_full` in `COMPOSITE_PRECALL_REFUSALS` | Zero-call PREFLIGHT `unsupported`; the coordinator advances only for proven capability codes | n/a | `test_full_support_mask_is_an_advanceable_precall_rejection`, `test_composite_precall_refusal_advances_only_for_proven_capability_limits` (mask mismatch does not advance) | safety-bound |
| Empty mask is a verified no-op | `composite_support_mask_empty`; job reason `COMPOSITE_EMPTY_MASK_JOB_REASON` = `candidate_support_mask_empty` | NO_OP before the editor. The job pauses in `needs_review` with its own reason only for the exact zero-call PREFLIGHT shape with that single code (PM decision pending user review) | n/a | `test_empty_mask_is_a_verified_no_op`, `test_empty_missing_and_mismatched_masks_stop_before_the_editor`, `test_empty_support_mask_no_op_pauses_with_its_own_reason` (an extra code falls back to `candidate_outcome_not_retry_safe`) | protocol-bound (job reason code) |
| Canvas refusal | `composite_canvas_unsupported` | A FIXED canvas or a different EXPLICIT size is refused before the call | n/a | `test_canvas_changes_are_refused_before_the_editor`, `test_cropped_or_resized_candidates_refuse` | safety-bound |
| Editor request mode under composite | Assembly sets `preservation_mode: semantic`; the policy mode is enforced on the final | Strategy/mode binding checked before the call | n/a | `test_pixel_exact_policy_is_met_only_by_the_verified_composite`, `test_strategy_and_mode_bindings_fail_closed`, `test_native_only_control_rejects_the_same_leaking_candidate` | safety-bound |
| Explicit strategy at every entry point | `assemble_correction_pipeline_input(preservation_strategy=)`, `CorrectionPipeline(preservation=)`, `TechnicalVerificationProfile.preservation` | Required keyword and type check (TypeError); the composer falls back to `NATIVE_ONLY_PRESERVATION` only when no route resolves, which yields `editor_route_unavailable` with no editor call | all profiles | `test_assembly_requires_an_explicit_strategy`, `test_technical_verifier_and_profile_guard_the_composite_contract` | safety-bound |
| Raw and final artifacts | `correction.store.artifact_root` (existing); kind `composite_candidate` | Final report binds artifact ID, final SHA and provenance; the delivered SHA must match the technical report | `dev.yaml` `./runs/corrections` | `test_openai_images_correction_route.py` durable composite artifact assertions; `test_local_composite_keeps_raw_and_delivers_exact_outside_pixels` | configurable |
| Composite image ID | Suffix `.composite`, with a hash fallback above the 128-character `RegistryId` limit | Valid, distinct `RegistryId` | n/a | `test_composite_image_id_stays_a_distinct_valid_registry_id` | protocol-bound |
| API receipt field | `CorrectionExecutionReceipt.composite_final_sha256` | `Sha256Digest` or null | n/a | Receipt assertion in `test_local_composite_keeps_raw_and_delivers_exact_outside_pixels` | protocol-bound |
| Deadline and cancellation | `correction.service.candidate_timeout_seconds` (existing) | Stop predicate checked before each feather pass, between composite steps, and between the composite and final verification. It is true on cancellation, a passed deadline, a non-boolean result, a bad clock or any error. An interrupted composite reports `cancelled` or `timed_out`, otherwise fails as `composite_interrupted` | `dev.yaml` | `test_cancellation_between_composite_and_final_verification`, `test_cancellation_or_deadline_stops_the_feather_loop`, `test_a_transient_stop_inside_the_feather_loop_fails_closed`, `test_feather_loop_stops_on_cancellation_or_deadline` | configurable |
| Feather CPU budget | `correction.preservation.<route>.max_feather_pixel_passes` | StrictInt 0 to `MAX_FEATHER_PIXEL_PASSES` (64 × 268,435,456) for a composite, `null` for `native_only`, required. Loading fails when `inner_feather_px × technical_verification.<route>.max_image_pixels` exceeds it | Every composite route 1,073,741,824 (2^30); native routes `null` | `test_feather_work_is_bounded_by_max_feather_pixel_passes` (16 passes, 17 fails, 64 with an explicit larger budget); invalid -1, MAX+1, 1.0 and None; `test_every_strategy_key_is_required` | configurable |
| Technical pixel-bound ceiling | `MAX_TECHNICAL_IMAGE_PIXELS` = 268,435,456, used by `technical_verification.<route>.max_image_pixels` and the feather-budget ceiling | Bounded validation limit | n/a | Existing technical-verification bound tests; `test_feather_work_is_bounded_by_max_feather_pixel_passes` asserts the product | safety-bound |
| PNG bit depth | IHDR byte 24 must be 8 (`_PNG_REQUIRED_BIT_DEPTH`) | Any other depth is refused as `*_pixel_format_unsupported` before decoding, for the source, candidate and final | n/a | `test_ambiguous_sources_and_candidates_refuse` (16-bit RGB and RGBA, source and candidate), `test_sixteen_bit_pngs_are_silently_truncated_by_pillow` | safety-bound |
| Colour signature | Carried: ICC profile, `gAMA`, `cHRM`, `sRGB`. Refused: `cICP`, `mDCV`, `cLLI`, `sBIT`, duplicates, `iCCP` with `sRGB` | The candidate must equal the source signature (`composite_candidate_color_mismatch`); ambiguous metadata is `*_color_ambiguous`; the final must equal the source signature, and the provenance binds `color_chunks` and `color_signature_sha256` | n/a | `test_source_color_metadata_is_carried_into_the_final`, `test_plain_images_record_an_empty_color_signature`, `test_candidate_in_another_color_space_is_refused`, `test_reverification_rejects_a_final_that_drops_the_color_metadata`, `test_ambiguous_sources_and_candidates_refuse` | safety-bound |
| Stored support mask | Artifact kind `support_mask` in `correction.store.artifact_root`; size at most `MAX_MASK_IMAGE_BYTES` | `CompositeRecord` requires the mask and checks its SHA-256 against the provenance; the final report links `support_mask_artifact_id` | `dev.yaml` `./runs/corrections` | `test_result_and_record_validators_bind_the_composite` (a different mask is refused), durable assertions in `test_verified_candidate_awaits_review_and_seed_reaches_the_server` | configurable (path); artifact-bound (digest) |
| Stored re-verification | `verify_stored_composite(store, record, max_image_pixels=)` | Reads the hash-bound report, the unique source artifact with the bound digest, and the raw, mask and final artifacts, then calls `verify_composite_outcome`; refuses a missing composite or an unbound source | n/a | `test_verified_candidate_awaits_review_and_seed_reaches_the_server` (zero outside mismatch from the store; an unbound source and a missing raw link are refused) | safety-bound |
| Candidate composite binding | `CorrectionJobStore.record_candidate` | The raw, composite and mask artifacts named by the report must belong to the job, have the right kind and match the provenance digests; missing fields or a missing raw link are refused | n/a | `test_composite_candidate_binding_is_checked_like_the_raw_artifact` (wrong kind, foreign job, digest mismatch, missing fields, missing raw link, a valid record succeeds) | safety-bound |
| One strategy per ordered policy | `correction.candidate_policy.ordered_service_ids` with `correction.preservation` | Ordered routes with more than one strategy fail at load; a non-ordered route may differ (PM decision pending user review) | All profiles comply | `test_ordered_routes_must_share_one_strategy`, `test_a_route_can_be_switched_back_to_native_only_by_configuration` | safety-bound |
| Automatic review refused for composite routes | `correction.review.mode` with `correction.preservation` | `automatic` fails at load while any ordered route composites, until review evidence is bound (PM decision pending user review) | `dev.yaml` `policy_selectable` (only `automatic` auto-accepts a candidate) | `test_automatic_review_is_refused_for_composite_routes`, `test_automatic_review_rejects_evaluation_only_route_even_with_cloud_policy` | safety-bound |
| Visual verifier input | `PipelineVisualVerifier(final_candidate=)` | Wrong role or missing raw candidate raises `visual_input_binding_mismatch` | n/a | `test_builder_judges_a_composite_final_bound_by_the_technical_report` | safety-bound |

No retained runtime literal is classified `defect`. Test-only values (synthetic 24x16 rasters, 8x8 masks) live only in the three new test files.

## Handoff

- **Current status:** `REVIEWING`. WP11 is implemented, CPU-tested and `gpu_live`-qualified on real rasters for SDXL and FLUX. Independent QA returned APPROVE WITH FIXES, and every QA item (P2-1, P3-1 to P3-8) is fixed and CPU-tested; the gates are clean (see "Independent-QA fixes"). The PM chose feather 0 after visual review. User seam review and the PM-pending decisions (empty-mask reason, automatic-review refusal, one strategy per ordered policy, and the review-evidence gate) are outstanding. Nothing is committed.
- **What was already done:**
  - Strategy configuration and validation in every correction profile.
  - The composite primitive and its pipeline, verifier, coordinator, store, API and operator integration.
  - The new and updated tests; the full suite passes.
  - Docs: `docs/editors.md` "Deterministic composite", `configs/README.md`, N035 plus its index row (now with a CPU cost section), and `implementation-notes.md` entries for WP11 and its QA fixes.
  - QA fixes:
    - 16-bit and colour-metadata refusals, and colour carry into the final;
    - the stored `support_mask` artifact with `verify_stored_composite`;
    - the `record_candidate` composite binding;
    - feather-loop cancellation and `max_feather_pixel_passes`;
    - the three configuration rules.
  - Live runs: SDXL and FLUX tags-mug through the in-process production composer, and SDXL and FLUX C07 direct edits.
  - Review sheets and hard/feather-4/feather-8 finals under `runs/r2-wp11-live/review/`.
  - Services stopped, and the GPU is back at 0 MiB.
- **What the next agent must do:**
  1. The PM confirms the QA fixes against the QA report (optionally a short QA re-check of the new audit rows).
  2. The user views `runs/r2-wp11-live/review/*/sheet-seam-crops.png` and `sheet-overview.png`; the PM already chose feather 0.
  3. The user decides the PM-pending items: the empty-mask reason, the automatic-review refusal, one strategy per ordered policy, and the review-evidence gate.
  4. Re-review the stale settings-hash bindings (P3-7) before any durable run: reviewed authorizations, support evidence and R1 manifests, including job `r2-tags-mug-20260925044605`. Re-review them; do not rebind them silently.
  5. WP12 re-qualifies the FLUX and Qwen HTTP reports (stale via `config.py`, `correction_composition.py` and `candidate_coordinator.py`) and then runs durable `correction-serve` through the composite.
  6. WP8 compares editors on composite finals.
  7. Qwen-Image needs a 1536x1024 geometry qualification before it can composite these fixtures.
- **What must not be repeated:**
  - Do not dilate or threshold the support mask.
  - Do not feather outward.
  - Do not treat a composite as evidence that the editor preserved pixels.
  - Do not re-bind or regenerate stale FLUX or Qwen HTTP evidence outside WP12.
  - Do not measure outside changes through a luminance conversion: it misses 1-level single-channel differences. Use a per-channel maximum.
  - Do not rerun the tags-mug SDXL and FLUX live cases just to regenerate identical seed-1729 candidates; the raw candidates are already stored and byte-identical.
  - Do not trust Pillow's decoded mode for bit depth: it reads a 16-bit PNG as 8-bit. Read the IHDR instead.
  - Do not raise `inner_feather_px` above 16 at the dev pixel bound unless `max_feather_pixel_passes` and the candidate deadline are raised with it.
