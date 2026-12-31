> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-SIZE-REF: generation output size follows the first reference (decisions 467, 470)

Status: **Implemented in one attempt, pending review (decisions 467, 470, 472).** Branch `r3-gen-size-ref-20261023`, base `f70a3fc5`. Requirements: R-260 (default resolution 1024, configurable; user references request-scoped), R-261 (T1 intent, T8 latency H200 generation <= 30 s), R-249 (latency), R-225 (reference trim fixes the roster order), R-242 (user references), R-248 (no silent policy cap: the clamp is default off), R-265 (no hard-wired choice). PM adds the new row (proposed `R-267`, decisions 467/470); `tasks/REQUIREMENTS.md` is not in this task's scope.

## Task brief

- **Task name:** R3-GEN-SIZE-REF
- **Responsible role:** implementer (Step 0 only until the plan is read)
- **Model / effort:** Sonnet 5.5 (`claude-sonnet-5-5`); effort not explicitly set by the brief
- **Preloaded skills:** none loaded (config-audit rules applied from CLAUDE.md section 5 and the template)
- **Expected output (goal, done check, scope):** see "Finish line" below. Scope proposal: new `src/image_correction/generation_output_size.py`; edits to `config.py`, `generation_pipeline.py`, `generation_pipeline_runtime.py`, `scripts/r3_e2e/preflight_check.py`, committed profiles, tests, docs. One owner per file.
- **Ignored evidence paths:** `configs/evaluation/*.local.yaml` (run-439 local profiles, Git-ignored, not read here); `.tmp/r3-gen439-s0/scopes.py` (PM main checkout, not read). Verdicts below do not depend on them, except Q5 which is marked.
- **What must not be repeated:** the reference downscale and send plan (`R3-gen-ref-downscale.md`), the per-reference size policy (`R3-multiref-size.md`), the request contract (`R3_REQUEST_V2_TASK.md`).

### Research required before code

1. Does the FLUX.2 Klein / Qwen-Image pipeline accept any `WxH` on the grid, and is latency a function of pixel count only? (Diffusers source at the pinned version.)
2. Gemini image `aspect_ratio` wire values and whether the provider follows a reference's aspect when none is named.
3. Hypothesis: the property-test API in the installed version (`requirements-dev.txt`).

### Configuration impact

New required profile block `generation_pipeline.output_size` (schema in `config.py`, sibling of `reference_send`): `policy`, `pixel_budget`, `max_aspect_error`, `aspect_clamp {enabled, min, max}`. Touches no model, endpoint, device, worker, lifecycle or timeout value. Interacts with the per-generator `client.request` bounds (`geometry_multiple`, `min_side`, `max_side`, `max_pixels`) and `output_geometry`, which are read, not changed. Full audit rows below.

## Step 0

### 1. Unknowns and failure modes

| # | Risk | Evidence | Handling |
|---|---|---|---|
| U1 | **User references have no consumer.** Admission refuses a non-null `user_references` (`user_references_unsupported`): production capability set is `aspect_ratio`, `size` (`generation_pipeline.py:406`, gate `:1956-1964`); `_Run.request_images` (`:1661`) is written and restored (`:2123`, `:2613`) and read nowhere else. `R3_REQUEST_V2_TASK.md:48,90` defers consumption to "P5". Examples 2 and 4 cannot occur in a live job today | grep of `request_images` / `user_references` in `generation_pipeline.py` | Q1 |
| U2 | The size is fixed at **admission** (`_resolve` -> `_resolve_geometry`, `generation_pipeline.py:1992`, `:650-692`), before retrieval. Auto references exist only inside `_execute` (`:3129-3135`). Size cannot stay an admission value for auto references | code | decide in `_execute`, carry on the stage context |
| U3 | Example 3 (5:1 -> 2240x448) violates the listener bounds: `max_side` 1536 (8 GB, `dev.yaml:1897`) and 2048 (H200 FLUX, `linux-h200.yaml:1509`); `normalize_generation` refuses a side outside `[min_side, max_side]` (`image_generation.py:474-480`) | probe table below | Q3 |
| U4 | Example 2 "896x1184" is 1,060,864 px, above 1,048,576. `size_exceeds_measured_capacity` (`generation_registry.py:293-306`) refuses any size above the measured `request.size` pixels, and `reference_send.max_pixels` is 1,048,576 | arithmetic | Q2 |
| U5 | A new **required** key changes the settings hash of every profile and makes every profile without it refuse to load, including the Git-ignored run-439 `*.local.yaml` profiles | decision 315; `GenerationPipelineSettings.require_explicit_profile` (`config.py:9286`) | merge after run 439 or PM patches the local profiles (Q5 / Evidence section) |
| U6 | EXIF: `reference_downscale` / `canonical_rgba8` path refuses EXIF-oriented references; the size read must not depend on a decode | `read_encoded_image_header` returns the oriented size without `load()` (`image_headers.py:169-199`) | read the oriented size with it |
| U7 | Gemini takes no `WxH` (`size_unsupported_by_generator`, `generation_pipeline.py:671-673`); only 14 aspect wire values (`generation_registry.py:112-127`) | code | Q4 |
| U8 | Resume and idempotent replay: `request_sha256` digests `resolved.size` (`:496-503`); a size decided later must not change the request digest, and a resumed job must re-derive the same size | code | keep admission value; record + digest + resume re-check like `reference_send` |
| U9 | Hooks/CI that read files: `config_effect_allowlist` ratchet (`tests/support/config_effect_allowlist.py`), the committed-profile ratchet tests of `reference_send`, `check_evidence_composition.py`, `tests/unit/test_auto_reference_reader_inventory.py:150` (counts `_resolve` readers in `generation_pipeline.py`) | grep | update in the same change |

### 2. Questions (ranked, each with a proposed answer)

1. **User-reference consumer (U1).** Implement the user-reference branch now as a tested rule (admission derives the size from the first user reference's bytes after `bind_request_images`, tests construct the service with `request_capabilities=ALL`, as `test_generation_request_images.py` does), and wire the auto-reference path fully; the user-reference path stays CPU-tested and inactive in production until P5 enables the capability? **Proposed: yes.** Alternative: wait for P5 and ship auto-reference only.
2. **Is `pixel_budget` a ceiling?** **Proposed: yes**, width x height <= `min(pixel_budget, client.request.max_pixels)`, so a measured `seconds_per_call` stays an upper bound; within it the largest grid pair whose aspect error is <= the new profile key `max_aspect_error` (committed 0.005, see the fit rule). Consequence: example 2 becomes 880x1168 (aspect error 0.46%), not 896x1184 (over the ceiling). Committed `pixel_budget` 1,048,576 (= today's 1024x1024). One extra profile key, so this is a question, not a silent addition.
3. **Backend bounds beat the aspect (U3).** When the long side would exceed `max_side` (or the short side fall below `min_side`), keep the aspect, shrink the pixel count and record `fit: side_limited` with the reason; the profile's `max_side` is not raised. Example 3 clamp off: 1536x304 on 8 GB, 2048x416 on H200 (2240x448 only where `max_side` >= 2240). An aspect so extreme that no grid pair fits (more than `max_side/min_side`, 24:1 on the 8 GB FLUX profile) is refused `output_size_unfittable`, never clamped silently. **Proposed: as stated.**
4. **Gemini.** Pick the allowed `aspect_ratio` nearest in log-ratio to the first reference's aspect, record requested and chosen; `pixel_budget` does not apply (the provider sizes the image). The clamp applies the same way. **Proposed: yes.** Source for "provider ignores reference aspect" is not verified (research item 2).
5. **Small scope calls.** (a) An explicit request `aspect_ratio` is an explicit user output choice and wins like `size`. (b) For auto references "first" = first reference of the verified bundle (roster 1 after `_verify_references`), literal reading of 1b; if the send plan then drops it, the size still follows it and the record says `source_sent: false`. (c) Config sits at pipeline level (`generation_pipeline.output_size`), not per generator, so the Gemini overlay and every other overlay stay byte-identical. **Proposed: all three.**

### 3. Plan (answers to the brief's six questions, with evidence)

**Q1. Where is the size decided today, per backend**

| Backend | Decided at | Grid, bounds | Configured or source |
|---|---|---|---|
| FLUX.2 local/HTTP (`kind: openai_images`, runtimes `managed_weellm`, `sglang_diffusion`, `vllm_omni`: `image_generation_client.py:44`) | admission: `_resolve_geometry` (`generation_pipeline.py:679-692`): `aspect_ratio` -> `output_geometry.aspect_sizes[ratio]`; `size` -> validated by `normalize_generation`; neither -> `output_geometry.default_size()` (today `1:1` = 1024x1024). Sent at `generate_call` (`generation_pipeline_runtime.py:970-977`) | grid `geometry_multiple` (config, FLUX only, `image_generation.py:293`); `min_side`, `max_side`, `max_pixels` (config). 8 GB: 16, 64..1536, 1,572,864 (`dev.yaml:1886-1898`); H200: 16, 64..2048, 4,194,304 (`linux-h200.yaml:1498-1510`) | all configured |
| Qwen-Image-2.1 (same `openai_images` client) | same path | grid 32, **source constant** `GEOMETRY_MULTIPLE` (`image_generation.py:48`, artifact-bound); `min_side` 32, `max_side` 1536, `max_pixels` 1,572,864 (`dev.yaml:1985-1997`) | grid artifact-bound, rest configured |
| Gemini | `_resolve_geometry` (`:671-678`): only `aspect_ratio` in `allowed_aspect_ratios`, else profile `aspect_ratio` (may be null = provider chooses); sent `generation_pipeline_runtime.py:1040` | 14 wire values (`generation_registry.py:112-127`, protocol-bound), `image_size` profile value | configured |
| With references on the local wire | `size` is required on `/v1/images/edits` with `canvas=none`, geometry exactly that size (`reference_generation.py:7`, `:680-682`) | same request bounds | the server never infers it from a reference, so the pipeline must send it |
| Measured-capacity guard | `size_exceeds_measured_capacity` (`generation_registry.py:293-306`) refuses sizes above the measured `request.size` pixels | profile | configured |

**Q2. Where are the references known.** User references: declared at admission (sha256, media type, label); bytes bound in `submit` right after `_resolve` (`generation_pipeline.py:2078-2079`) and restored on resume (`:2613`). The transport already read their headers (`generation_jobs_api.py`, `read_encoded_image_header`). Auto references: `_execute` order is planning (`:3073`) -> retrieval (`:3129-3135`, R-225 trim inside the allocator fixes the roster order) -> `_verify_references` (`:3698`, verification drops and **renumbers 1..N**, `generation_reference_verification.py:311-315`, invariant `generation_references.py:426`) -> `plan_reference_send` (`:3144`, may drop, renumbers) -> prompt -> `_generate` (`:3203`). So the size is decided **after** verification and trimming, **before** `_generate`; verification and trim decide which reference is first, the size rule adds no ordering of its own. Plan: decide in `_execute` between the send plan and `_generate`, put the result on `run.record["output_size"]` and on the stage context (`StageContext.output_size`, falling back to `submission.size`); user references decide at admission after `bind_request_images` and set `ResolvedSubmission.size` before `sha256()`; `requested.size` stays `None` so the request digest keeps "omitted != explicit" (`:488-504`).

**Q3. Which size.** The oriented original from the header (`image_headers.read_encoded_image_header`, bytes already in hand, bounded, no pixel decode; handles EXIF 5-8). `image_transfer.ImageTransferRecord` is VLM-transfer only (original oriented frame, `image_transfer.py:120-190`); `reference_downscale` / `ReferenceSendPlan.sent[*]["original_width"/"original_height"]` already carry the same oriented numbers for FLUX sends (`generation_reference_send.py:137-171`). Never the downscaled copy (it is rounded to the 16 grid and capped, so its aspect differs by up to `max_aspect_error` 0.02). An unreadable header cannot reach this point (transport and plan refuse it). The aspect is kept as the integer pair, not a float.

**Q4. Config shape.** `generation_pipeline.output_size` (required in every committed profile, no source default, decision 315), pipeline level like `reference_send` (`config.py:9083`, `:9272`):

```yaml
output_size:
  policy: first_reference      # first_reference | fixed (fixed = today's output_geometry default)
  pixel_budget: 1048576        # ceiling in pixels
  max_aspect_error: 0.005      # relative width/height error the grid rounding may add
  aspect_clamp: {enabled: false, min: "1:2", max: "2:1"}   # W:H, lowest terms; default off
```

Validators: `max_aspect_error` float in (0, 1), strict; `policy` closed set; `pixel_budget` int >= 1 and `>= grid**2` for every enabled local generator, `<= client.request.max_pixels`, `<=` the measured `request.size` pixels while a batch is measured (the same cross-check style as `reference_send` vs `source_max_pixels`); `aspect_clamp` all three keys required even when disabled, `enabled` strict bool, `min <= max` as exact integer cross-products, both in lowest terms. The grid, `min_side`, `max_side` are read from each generator's `client.request`; Qwen's grid is `GenerationSettings.geometry_divisor()`. No value is copied into the new block.
Records and digests (new `record["output_size"]`, schema `generation-output-size-v1`, SHA-256 over the canonical body, recomputed by `scripts/r3_e2e/preflight_check.py`): `policy`, `explicit` (request named size or aspect), `source` (`user_reference` ordinal / `auto_reference` asset id + roster index / `none`), `source_original_sha256`, oriented `source_width/height`, `source_sent`, `pixel_budget`, `grid`, `min_side`, `max_side`, `max_pixels`, `fit` (`""`/`side_limited`), `aspect` (reduced integer pair), `clamp {enabled, min, max, applied, original_aspect, clamped_aspect}`, `size` (`WxH`). The bytes-to-backend size is checked against it immediately before the call (`output_size_binding_mismatch`); resume re-derives and compares (`output_size_changed`), mirroring `reference_send_changed` (`:3325-3326`). Request digest unchanged.

Fit rule (one pure function, `generation_output_size.fit_output_size`): clamp the aspect if enabled; take every grid pair inside `[min_side, max_side]` with `w*h <= cap`; among the pairs whose relative aspect error is <= `max_aspect_error` (a fourth profile key, committed `0.005`, same meaning as `reference_send.max_aspect_error`) choose the **largest pixel count**; if none is within tolerance choose the least error and record it (`aspect_error`, `within_tolerance: false`), never silently. A neighbour-only rule (grid floor / floor+g around the ideal size, like `planned_reference_size`) was probed first and rejected: it gives 2288x448 (2.1% error) for 5:1, not the brief's 2240x448. The search is at most (max_side/grid)^2, about 9,000 pairs on the 8 GB FLUX profile. Probe (scratch, not committed; `cap` 1,048,576; tolerance 0.005 unless stated; bounds 64..1536 unless stated):

| Case | FLUX g16 | Qwen g32 | Brief |
|---|---|---|---|
| ex1 4096x2430 | 1328x784 (0.49%) | 1312x768 (1.35%, no pair within tol, least error) | 1328x784 matches |
| ex2 768x1024 | 880x1168 (0.46%) | 864x1152 (0%) | "896x1184" is over the ceiling (Q2) |
| 16:9 | 1360x768 | 1344x768 | n/a |
| ex3 5:1, bounds up to 2560 | 2240x448 (0%) | not probed | 2240x448 matches |
| ex3 5:1, clamp off, 8 GB bounds | **1536x304, `side_limited`** (neighbour probe; tolerance variant to be re-run in attempt 1) | 1536x320 (neighbour probe) | 2240x448 impossible (Q3) |
| ex3 5:1, clamp off, H200 bounds | **2048x416, `side_limited`** (neighbour probe) | n/a | same |
| ex3 5:1, clamp 1:2..2:1 | 1440x720 (exact 2:1; tolerance 0.02 gives 1456x720) | 1440x704 (neighbour probe) | "about 1456x720" |

The tolerance is the one number that moves "about" results (0.005 reproduces the brief's 2240x448 and 1328x784, 0.02 reproduces its 1456x720); the committed value 0.005 is my proposal, the PM can pick another. Extreme ratios still lose accuracy to the grid (a 30:1 strip on the 8 GB profile is 1536x64, 20% error); the record carries the measured error, and the refusal `output_size_unfittable` applies only when no pair exists at all.

**Q5. Evidence and pinned files.**
- Modules: new `generation_output_size.py` is in no evidence scope. `generation_pipeline.py`, `generation_pipeline_runtime.py` and `generation_reference_send.py` are in none (grep of the scope lists). The unavoidable edit is `config.py` (new settings model, like `reference_send`): `config.py` is in the FLUX HTTP implementation list (`flux2_private_http.py:131` area, `IMPLEMENTATION_FILES`), `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py` and the live smokes. Expected stale: **FLUX 06 (HTTP), 07 (Images Edit), 07g (global edit, derives from 07's list)**, Qwen rows (already unqualified), `embedding_live_smoke` (bound nowhere). FLUX **05** (service) stays valid if `image_generation.py`, `image_generation_client.py`, `image_headers.py`, `reference_generation.py`, `image_transfer.py` and the `flux2_*` files stay untouched; this plan does not touch them. Exact set: PM's `scopes.py` plus `check_evidence_composition.py` after the code (not run here: CPU-only task, no `.tmp/r3-gen439-s0`).
- I avoid `generation_registry.py` (4 scopes) on purpose; `config.py` is the single covered edit, same cost as `R3-gen-ref-downscale.md` (stale list there).
- Run-439 pinned files stay byte-identical: overlays `route-a-generation`, `concept-pool-route-a`, `claude-haiku-primary-arm`, `claude-haiku-primary-verifier`, the manifest `haiku-arm-jobs-439-20261021.json`, and every overlay (none names `output_size` or `reference_send`; grep). The new block goes only into base profiles: `configs/dev.yaml`, `linux-h200.yaml`, `evaluation/r3-gen-8gb.example.yaml`, `evaluation/r3-gen-8gb-correction.example.yaml`, `external-sglang-qwen-image-2-1.example.yaml`, `qwen-image-2-1.example.yaml` (the six committed files carrying `reference_send`). The Git-ignored `r3-gen-8gb-w4-*.local.yaml` profiles would refuse to load: **the PM patches them or merges after run 439** (Q5 in "Questions" is the only reason this is flagged; the choice is the PM's).

**Q6. Latency and VRAM, non-square at the same pixel budget.**
- Documented/source basis, not measured: the DiT sequence length is `w*h/256` latent tokens (VAE /8, patch 2), so equal pixel counts give equal token counts; aspect does not enter the cost. Because the fit is a ceiling, every size is <= today's 1,048,576, so latency and peak VRAM are <= the 1024x1024 figures: 8 GB measured `seconds_per_call` 57.9 (`R3-fable-pipeline-review.md:54`, summary; its source `R3_GPU_ROUND3_TASK.md:46` not read). Reference-conditioning tokens (about 0.19-0.20 MiB each, `R3-multiref-size.md:35`) depend on the references, not on the output aspect.
- Not verified (assumption): VAE decode memory for a 21:1 strip and the H200 T8 (<= 30 s) number; no GPU in this task. Proposed single GPU check after merge, with a GPU go: one FLUX job each at 1328x784 and 880x1168 on 8 GB reading peak board MiB and wall time against the 1024x1024 baseline; H200 the same. Until then T8 is not claimed for non-square sizes.
- The measured-capacity guard keeps a later `seconds_per_call` measurement an upper bound.

### Test plan (CPU; unit tests only, tiny synthetic images, no GPU, no network)

1. **Examples as tests:** ex1 (4096x2430 auto reference -> 1328x784), ex2 (768x1024 then 1920x1080 -> first's aspect, 880x1168; reversed order flips it), ex3 (5:1 clamp off -> `side_limited` 1536x304 on 8 GB bounds, 2240x448 under bounds with `max_side` >= 2240; clamp on 1:2..2:1 -> 1440x720, record holds original and clamped aspect), ex4 (user `size` 1024x1024 with references -> 1024x1024, `explicit: true`; also request `aspect_ratio`), ex5 (edit path: no edit module imports the new module; `require_same_size` tests unchanged).
2. **Ordering:** no user reference + auto bundle whose first reference verification dropped -> second one decides; all dropped / retrieval off / unavailable / planner down (`_generate_without_planner`) -> today's default size; user references win over auto ones; `fixed` policy with references -> default.
3. **Orientation:** a JPEG with EXIF orientation 6 (100x200 stored) -> landscape.
4. **Property (Hypothesis, `ci` derandomized profile; `explore` for reviewers):** for random reference aspect, budget, grid in {16, 32}, bounds: sides multiples of the grid, inside bounds, `w*h <= cap`; the chosen pair's aspect error is <= `max_aspect_error` whenever a brute-force oracle finds any pair within it, and equals the oracle's least error otherwise; no in-tolerance pair has more pixels than the chosen one; width/height swap symmetry; clamp on -> output aspect inside `[min,max]` within the same grid bound; clamp off -> equals the reference aspect within it; idempotence (fit of the output aspect at the same budget returns the same size).
5. **Config, per field, override + refusal:** `max_aspect_error` (0.02 changes ex3-clamp to 1456x720; missing, 0, 1, negative, int, NaN, bool refused); `policy` (both values change behaviour; unknown, missing, non-string refused); `pixel_budget` (override changes the size; missing, 0, negative, bool, float, above `max_pixels`, above measured `request.size`, below `grid**2` refused); `aspect_clamp` (`enabled` true/false; non-bool, missing key, `min > max`, bad grammar, non-lowest-terms, zero term refused); every committed profile carries the block (ratchet over `configs/`); `config_effect_allowlist` shows every key read.
6. **Backends:** FLUX grid from `geometry_multiple`; Qwen grid 32; Gemini nearest allowed ratio (+ clamp) and `aspect_ratio` sent, never `size`; sglang / vLLM-omni example profiles load with the block.
7. **Record / binding / resume:** schema and digest recompute; tampered size -> `output_size_binding_mismatch`; resumed job with changed profile -> `output_size_changed`; request digest unchanged by the policy; preflight check recomputes the digest and flags `absent` on an older job.
8. **Concurrency/lifecycle:** none added (pure function, no resource); stated for the audit.
9. **Targeted mutants (about 6, scratch copy, focused tests, `-n` <= 2):** ceiling `<=` -> `<`, grid floor vs ceil, swap w/h, clamp bound `<` vs `<=`, "first" index 0 -> 1, explicit-size precedence removed, orientation swap removed.

### Finish line (checkable without the user)

- The five approved examples pass as named tests; the property test passes under `ci` and a 500-example `explore` run.
- Every config row below has an override and a refusal test that pass; all six committed profiles load with the block; the profile ratchet and the config-effect allowlist tests pass.
- `ruff format --check`, `ruff check`, `mypy` on the changed files: reported verbatim once.
- `git diff --stat` shows no change to any file named in the pinned list (overlays, haiku manifest) and none to `image_generation*.py`, `image_headers.py`, `image_transfer.py`, `reference_generation.py`, `flux2_*`, editor and correction modules.
- Docs updated once at acceptance: `docs/generation-pipeline.md`, `configs/README.md`, new `docs/note/R3-gen-size-ref.md` + `docs/note/README.md` index, `implementation-notes.md`; stale evidence list written into the handoff.
- `not_run` listed: GPU latency/VRAM check, FLUX 05-07g requalification, Windows CI, `check_evidence_composition.py`.

### Configuration audit (final; tests in `test_generation_output_size.py` = P, `..._pipeline.py` = S)

| Operational value | Config path | Validation | Profile | Override / refusal tests | Class |
|---|---|---|---|---|---|
| size policy | `generation_pipeline.output_size.policy` | closed `Literal` first_reference / fixed | six committed + twelve local | P `test_a_non_default_block_is_accepted_and_reaches_the_pipeline`, S `test_the_fixed_policy_keeps_the_default_size_with_references`; refusal P `test_output_size_refuses_invalid_values`, `test_every_output_size_key_must_be_declared`, `test_the_pipeline_requires_the_output_size_block` | configurable |
| pixel budget | `...output_size.pixel_budget` | strict int >= 1; <= generator `max_pixels` and the measured `request.size` pixels; >= `min_side**2` | 1,048,576 | P `test_a_non_default_block...`, S `test_a_non_default_budget_and_an_enabled_clamp_change_the_size_the_job_gets`; refusal P `test_the_pixel_budget_is_checked_against_every_enabled_generator`, `test_a_measured_batch_bounds_the_budget_by_its_measured_size`, `test_output_size_refuses_invalid_values` | configurable |
| aspect rounding tolerance | `...output_size.max_aspect_error` | strict float in (0, 1), no NaN | 0.005 | P `test_a_looser_tolerance_changes_the_pair` (0.02 -> 1456x720), `test_a_tolerance_the_grid_cannot_reach_is_flagged_not_hidden`; refusal `test_output_size_refuses_invalid_values`, key-declared test | configurable |
| aspect clamp on/off | `...aspect_clamp.enabled` | strict bool, committed `false` | all | P `test_example_3_with_the_clamp_on_the_panorama_becomes_two_to_one`, S clamp test; refusal `test_the_aspect_clamp_refuses_invalid_values`, `test_every_clamp_key_must_be_declared` | configurable |
| clamp range | `...aspect_clamp.min/max` | W:H lowest terms, four-digit terms, min <= max | `1:2`, `2:1` | P `test_property_the_clamped_aspect_stays_inside_the_range`, `test_the_clamp_records_the_original_and_the_clamped_aspect`; refusal `test_the_aspect_clamp_refuses_invalid_values` | configurable |
| grid, side bounds, max pixels | `generators.<id>.client.request.*` (existing) | existing | existing | read only; `test_a_square_reference_gives_the_old_default_and_the_qwen_grid_is_32`, `test_a_measured_batch_or_a_smaller_generator_limit_lowers_the_ceiling` | configurable (FLUX grid) / artifact-bound (Qwen 32) |
| Gemini allowed ratios | `generators.<id>.allowed_aspect_ratios` (existing) | non-empty when an enabled hosted generator exists | existing | P `test_a_hosted_generator_records_the_requested_and_the_chosen_ratio`, `test_nearest_aspect_ratio_is_by_log_ratio_and_first_on_a_tie` | configurable (wire values protocol-bound) |
| schema id `generation-output-size-v1`, reasons, refusal codes | source | digest | n/a | P `test_the_plan_digest_follows_every_setting_and_the_source`, `test_the_binding_and_problem_checks_refuse_a_tampered_record` | protocol-bound |
| fit rule (largest pixels in tolerance, else least error, `side_limited` flag) | source | algorithm | n/a | P Hypothesis property vs a brute-force oracle | protocol-bound (algorithm, not a choice) |
| literals retained in the changed path | `1.0`/`0.0` tolerance interval bounds, clamp term width 4 digits | parser bounds | n/a | refusal tests above | protocol-bound; no `defect`, no hidden default |

Mutants (scratch copy `.tmp/r3-gen-size-ref/mut`, focused tests, `-n 2`, 16 run): killed M1 `>`->`<` pixel preference, M2 ceiling +grid, M3 `side_limited` and->or, M4 clamp bound flipped, M5 last instead of first sent reference (after adding a two-reference test), M6 last user reference, M7 explicit precedence removed, M8 measured cap `min`->`max`, M9 equal-distance tie takes the last ratio (after adding a tie test), M10 source roster index +1, M11 resume digest check inverted, M12 `generate_call` ignores the decided size (after adding `test_the_production_generate_call_sends_the_decided_size_not_the_admitted_one`), M13 budget check `>`->`>=`, M14 clamp range check flipped, M15 aspect not reduced. Survived: M16 (the `not explicit` guard before the header read removed): equivalent in effect, `plan_output_size` returns the explicit reason before it uses the reference; the guard only avoids a needless header read, and the only difference is a refusal for an unreadable reference on an explicit job (not tested).

Checks run once on the final bytes: `ruff format --check` ("8 files already formatted" before the last test additions; the two added tests re-formatted and re-checked clean), `ruff check` ("All checks passed!"), flake8 exit 0, `mypy --platform win32` and `--platform linux` ("Success: no issues found in 399 source files" each). Tests: wide batch (golden, failures, resume, reference send, Gemini, count reseed, request images, preflight, the two new files) 677 passed; pipeline test file 17 passed after the last addition.

### Research evidence (so far)

| Question | Source | Raw / summary | Finding | Class |
|---|---|---|---|---|
| Where is size decided, grids, bounds | files and lines in section Q1 | raw | as tabled | source-verified |
| Verification renumbers the roster | `generation_reference_verification.py:311-315`, `generation_references.py:426` | raw | first kept = roster 1 | source-verified |
| Oriented size without decode | `image_headers.py:169-199` | raw | EXIF 5-8 swap | source-verified |
| User references unconsumed | `generation_pipeline.py:406,1956-1964`; `R3_REQUEST_V2_TASK.md:48,90` | raw | refused by name in production | source-verified |
| Latency depends on token count | Diffusers `pipeline_flux2_klein.py` (cited by `R3-multiref-size.md`, `N032`), not re-read | summary | equal pixels, equal tokens | assumption (needs GPU check) |
| Gemini provider ignores reference aspect | not researched | none | | assumption |
| Fit rule outputs | `.tmp/r3-gen-size-ref/clamp_probe.py` (kept, 60 lines, Git-ignored; the neighbour-rule rows come from two first probes, `fit_probe.py` and `fit_probe2.py`, left in the harness scratchpad because the write guard denied deleting them) | experiment (CPU) | table in Q4 | experiment |

## PM rulings (PM decisions pending user review; decision 472 "A": 470 merges before run 439 resumes)

1. User references: build the selection rule now as a pure function (user references first, in the user's order, else the sent auto ones); CPU tests; production admission still refuses `user_references` (P5), no new live path.
2. `pixel_budget` is a hard ceiling; `max_aspect_error` is a required key (committed 0.005); the examples become the exact fit results (880x1168, 1440x720).
3. Backend side bounds keep the aspect and shrink (`side_limited`, original and fitted sizes recorded); refuse with a closed code only when no grid pair fits; the user clamp stays default off.
4. Gemini: nearest allowed aspect ratio, recorded as `approximated` (requested, chosen); no live Gemini call.
5. (a) request `aspect_ratio` is explicit and wins; (b) CHANGED: "first reference" = the first verified reference that is in the final send plan, so a size never follows an image the generator does not receive; record its asset id, sent position and verified roster index; (c) pipeline-level config.
6. Patch every Git-ignored `configs/**/*.local.yaml` that carries `generation_pipeline` with the new keys, backing each up first (create-only) to `.tmp/local-profile-backup/20261023-470/` in the main checkout.

## Steps (one attempt after the go)

1. Config: `GenerationOutputSizeSettings` / `GenerationAspectClampSettings` in `config.py`, required `output_size` on `GenerationPipelineSettings`, cross-check vs each enabled generator (`max_pixels`, measured size, `min_side**2`, Gemini ratios). Six committed profiles carry the block.
2. Module `generation_output_size.py` (pure fit: grid search, largest pixel count within tolerance, least error otherwise, `side_limited` from the unconstrained pair; clamp; Gemini nearest ratio; record + digest + problem/binding checks).
3. Wiring: `_decide_output_size` in `generation_pipeline.py` (after the send plan and prompt, so only a sent reference decides; resume re-derives, `output_size_changed`); `StageContext.output_geometry`; `generate_call` reads it.
4. Tests: `test_generation_output_size.py` (examples, Hypothesis property, plan/record, config override and refusal, profile ratchet); `test_generation_output_size_pipeline.py` (service level). Local profile patch, mutants, lint, commit: pending (see Handoff for the final state).

Progress (final): steps 1-4 done. `test_generation_output_size.py` (pure, config, property, ratchet) and `test_generation_output_size_pipeline.py` (16 service tests: resume, binding, explicit, fixed, clamp, no-reference, send-plan source). `test_auto_reference_off_golden.py` re-pinned for dev (`112c2ebd...`) and linux-h200 (`34e60cd5...`) (the new key alone changes them). `scripts/r3_e2e/preflight_check.py` checks `record["output_size"]` (digest + source = first sent reference; `absent` for older jobs). Twelve local profiles backed up (create-only, sha-verified) to main `.tmp/local-profile-backup/20261023-470/configs/evaluation/` and patched; all load under the new code: `r3-gen-8gb-w4-{edit-haiku-global,edit-haiku,edit-merged,edit,gen,global-q-none-439,global-q,haiku-439,haiku-verify,haiku,qwen}.local.yaml` and `r3-w4-s6-flux2.local.yaml` (all in `configs/evaluation/`, main checkout, Git-ignored, not in the commit).

Deviation recorded: the Hypothesis property cannot hold "within tolerance or `side_limited`" for every aspect, because a 32-pixel grid (Qwen) or a coarse grid at an extreme aspect has no in-tolerance pair. The property asserts instead: within tolerance whenever any pair is, else the least reachable error with `within_tolerance: false` in the record.

## Handoff

- **Current status:** implemented in one attempt, working tree only: the git guard denied `git add` and `git commit` for this worker, so nothing is committed or pushed (the PM commits, suggested message ending "(pending review)"). Docs untouched by design (decision 113: the accepted attempt or the PM updates `docs/generation-pipeline.md`, `configs/README.md`, the note and index, `implementation-notes.md` once).
- **What was already done:** everything under Steps 1-4 and the audit above; twelve Git-ignored local profiles patched with backups.
- **What the next agent must do:** review the delta; the PM runs `scopes.py` and `check_evidence_composition.py` for the stale set (expected FLUX 06, 07, 07g and the Qwen rows via `config.py`; FLUX 05 stays valid); after merge one GPU check of latency and peak VRAM at 1328x784 and 880x1168 against 1024x1024 (not run); Windows CI by dispatch.
- **What must not be repeated:** the fit probes, the local profile patch and backup, the lint and mutant runs on these bytes.
- **`not_run`:** GPU latency/VRAM, FLUX 05-07g requalification, Windows CI, `check_evidence_composition.py`, full suite, live Gemini call, user-reference live path (P5), research item 2 (provider aspect follow) not researched.

## Review (single pass, decision 112; reviewer Sonnet 5.5, read-only, range `f70a3fc5..ea839cf8`)

**Verdict: NOT READY** (one P2, evidence checker only; runtime and config are clean).

### Findings

| # | Sev | Where | Probe | Observed vs expected | Minimal fix | Class / siblings |
|---|---|---|---|---|---|---|
| F1 | P2 | `scripts/r3_e2e/preflight_check.py:594-598` (`_output_size_source_problem`), called at `:685` | `_output_size_source_problem({"source": {auto_reference...}}, None)` returns `source_without_send_record`. A hosted (Gemini) job has `reference_family=None` (`generation_pipeline_runtime.py:428`), so no `reference_send` record, but its applied `output_size` carries `source` (`generation_pipeline.py:3363-3395`). The tracked test pins the `None` case as the refusal (`test_generation_output_size_pipeline.py:100`) | Observed: every valid cloud job that sent a reference raises `output_size_invalid` in `check_references`. Expected: pass; the first-sent identity should be checked against `reference_trim.sent` (or the retrieval record), as `reference_send_absent` already exempts `generator_route == "cloud"` (`:656`) | When `send` is absent and the route is cloud, compare `source.reference_asset_id` and `verified_roster_index` with `reference_trim.sent[0]`; keep `source_without_send_record` only for a self-hosted route. Add a cloud-route test | evidence-binding false FAIL; siblings: the `reference_send_absent` route exemption (handled), `sent` empty (handled) |
| F2 | P3 | `preflight_check.py:594-609` | Mutant removing the `verified_roster_index` comparison survived (17 pipeline tests pass) | The roster position binding is untested | One test with a changed `verified_roster_index` | test gap |
| F3 | P3 | `preflight_check.py:678-682` | reading | A job with sent references and no `output_size` record is `absent` and passes, unlike `reference_send_absent`. The checker also never compares the record's policy, budget, tolerance and clamp with the loaded profile (`reference_send` does) or recomputes the fit | Fail `output_size_absent` under a profile that declares the block (self-hosted or cloud, references sent); compare the four settings with the profile | evidence completeness |
| F4 | P3 | `generation_output_size.py:186-217` | 100:1 on 8 GB bounds gives 1536x64 (aspect lost, `side_limited` true, `within_tolerance` false) | PM ruling 3 says `side_limited` keeps the aspect; for aspects beyond `max_side/min_side` it cannot. Recorded, not hidden. `output_size_unfittable` is raised only when no pair exists | Document in the note | spec wording |

### Verified clean

- Fit: own brute-force oracle over 4000 random cases (grid 16/32/64, bounds, ceilings, tolerance 0.001-0.1, extreme aspects): 0 mismatches (within tolerance: largest pixel count; else least error; sides on grid, in bounds, `w*h <= cap`).
- Hypothesis: both new test files pass under `--hypothesis-profile=explore` (82 passed).
- Config and ratchets: 795 tests passed (pipeline config, config-effect gates and scan, key effect, off-golden, reader inventory, H200 profile, evidence scopes, evidence checkers, non-runtime profiles, config).
- Profiles: 8 committed files carry `generation_pipeline`; the six base profiles have the block; the two overlays (`gemini-generator`, `route-a-generation`) are partial and merge onto a base. `git diff --stat` touches no overlay, no haiku manifest, no editor, `image_*`, `flux2_*` or `reference_generation` file.
- Stale evidence set (PM `scopes.py`, since `f70a3fc5`): flux_http, images_edit micro_batch, capacity_one and global, embedding_live (all through `config.py`); flux_base and flux_service unchanged (FLUX 05 stays valid).
- Mutants (3, scratch copy, focused tests, 2 workers): M1 preflight roster-index comparison removed: SURVIVED (F2). M2 `explicit` ignores `aspect_ratio`: killed. M3 `source_index` ignores the send plan: killed (`test_the_next_sent_reference_decides...`).

### Coverage

| Dimension | Result |
|---|---|
| Fit, grid, ceiling, bounds, clamp off/on, extreme aspects | clean (F4 wording only) |
| EXIF | clean: `read_encoded_image_header` on `images[blob_id]` (original bytes, blob id unchanged by the plan's `model_copy`), oriented size, no `load()` |
| Selection (sent only) | clean: `sent_records` is the post-trim, post-verification, post-plan, post-`send_references` list; a not-sent reference gives `no_reference_sent` and the default size |
| Roster and identity in record and digest | clean: ordinal, asset id, original sha, oriented size and verified roster index are in the digested body |
| Precedence, edit, no-reference | clean: explicit `size` or `aspect_ratio` skips the rule; fresh `run.context()` per generate call carries the decided geometry; edit modules untouched; text-only keeps the admitted geometry |
| Decision 315 fallbacks | clean: every key required (policy, budget, tolerance, three clamp keys); no source default |
| Config rows | clean: override and refusal tests exist per key; budget cross-checked per enabled generator |
| Resume | clean: stored digest compared, `output_size_changed` |
| Lifecycle and cost | clean: header read only (bounded by `reference_send.max_decode_pixels`, no decode), fit is at most about 100 widths, no resource held |
| Preflight and evidence | F1, F2, F3 |
| Scratch | removed |

## Delta review (fix round 1, range `ea839cf8..fa85222d`; reviewer Sonnet 5.5, read-only)

**Verdict: NOT READY** (one P2 in the F1 fix; F2, F3, F4 fixed).

| # | Sev | Where | Probe | Observed vs expected | Minimal fix | Class |
|---|---|---|---|---|---|---|
| D1 | P2 | `scripts/r3_e2e/preflight_check.py:603-624` (`_first_kept_asset`) | Real pipeline job (`verifying_setup`, verdicts `R1=drop_conflict`) on a scratch copy | `retrieval.reference_trim.sent` is written from the already verified bundle (`generation_pipeline.py:3822`, after `_verify_references` at `:3783`; `apply_reference_verdicts` drops and renumbers), so it is `['asset-hat-1','asset-cat-2']` while the verdicts are keyed by the retrieved roster (`R1 drop, R2 keep, R3 keep`). The helper walks `sent` as if it were the retrieved list and returns `asset-cat-2`; the pipeline's source is `asset-hat-1` (`bundle.references[0]`). Expected `asset-hat-1`. Wrong result: a valid hosted job whose first retrieved asset was dropped gets `output_size_invalid`, and a record that followed the wrong asset passes. The new test uses a hand-made record (verdicts over an unverified `sent`), so it pins the wrong semantics | Compare with `trim["sent"][0]` (already the first verified reference sent; verification off, unavailable or all dropped is still right or empty); drop the verdict walk; test with a record taken from a real verified job | evidence-binding; siblings: verification off (ok), all dropped (`sent` empty, ok), re-ordered roster (unaffected by `sent[0]`) |

- F1 other routes: self-hosted (send record) and verification-off hosted are right; only a dropped first asset breaks.
- F2 fixed (every identity field and `verified_roster_index` tested). F4 fixed: `closest_pair` is inside `fit`, so the record digest covers it (no stored digest or golden pins the fit body; `_fit_problem` recomputes it; `output_size_problem` hashes the whole body).
- F3: `output_size_absent` needs `sent` and policy `first_reference`; explicit size, no-reference, `fixed` and unprofiled runs are exempt (the pipeline always writes the record, `applied: false` for explicit). Note (P3, nonblocking, same as `reference_send_absent`): a job stored before 470 and checked under a profile that now carries the block is refused as absent. `profile_mismatch_*`, `fit_differs`, `fit_above_budget`, `clamp_differs` reproduce for honest records. A record states its own grid and bounds (not in the profile), so only the budget and self-consistency are enforced.
- Checks: 3 focused files (`test_generation_output_size.py`, `..._pipeline.py`, `test_r3_e2e_preflight.py`), 2 workers: 291 passed. Mutants (scratch): M1 `_fit_problem` expects `closest_pair` False: killed; M2 drop the `sent` condition of `output_size_absent`: killed. Scratch removed.

## Fix round 2 (D1, the last round; implementer Sonnet 5.5)

- **D1 fixed:** `_first_kept_asset` is now `_first_sent_asset` (`preflight_check.py`): the hosted source is compared with `reference_trim.sent[0]`; the verdict walk is gone (`sent` is written after verification, so it is already the kept, renumbered list). Self-hosted path unchanged.
- **Sweep (bug class: a `sent` list indexed with retrieved-roster ids):** checker sites reading `sent` (`_proof_cap`, `_proof_keyword_limit`, `_bind_roster_to_trim`, `_send_plan_survivors`, the bound-asset check) use it as a list or set of asset ids; `_verdict_proof` counts verdict values only. In `src`: `_decide_output_size` takes `sent_records[0]` and the send plan's `source_roster_index`; `generation_jobs` only compares `reference_trim_of(bundle)`. No other site pairs `sent` with `R<n>` keys. Nothing else changed.
- **Tests:** the hand-made verdict test in `test_generation_output_size_pipeline.py` is replaced by REAL pipeline jobs (`verified_hosted_job`: scripted VLM, real verification stage, route label cloud): `R1=drop_conflict` (`sent` = `asset-hat-1`, `asset-cat-2`; passes with `asset-hat-1`, fails with `asset-cat-2` and the dropped `asset-cat-1`), verification off, all dropped (no source; a forged source fails), four drop sets that renumber the roster. The preflight test of the same name now pins "the trim head, whatever the verdicts say".
- **Checks (once):** 3 focused files, 2 workers: 298 passed; the pipeline file again after the import/format-only edit: 25 passed. `ruff format --check`: "3 files already formatted"; `ruff check`: "All checks passed!"; flake8 exit 0; `mypy --platform win32` and `--platform linux`: "Success: no issues found in 399 source files" each. Mutants (scratch copy, focused tests): M1 head -> last: killed; M2 empty `sent` returns a constant (`'x'`): survived (equivalent: no real asset id equals it), the variant returning `asset-cat-1`: killed; M3 hosted `verified_roster_index` check flipped: killed.
- **Docs (decision 113, accepted attempt):** `docs/generation-pipeline.md` (new section), `docs/note/R3-gen-size-ref.md` + index row, `configs/README.md` (the `output_size` keys). P3 limit recorded: a pre-feature stored job checked under a profile that carries the block reads as `output_size_absent`, as `reference_send_absent`.
- **Not touched:** `implementation-notes.md`, `tasks/STATUS.md`, `scripts/r3_e2e/README.md` (PM-owned or not named). `not_run`: GPU checks, FLUX requalification, Windows CI, full suite.

