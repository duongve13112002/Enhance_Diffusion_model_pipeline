> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-REF-DOWNSCALE task file

Branch `r3-gen-ref-downscale-20261022`, base `20eb51fd`. Requirements: R-261 (references reach FLUX), decisions 55, 59, 439 B.

## Step 0 (decision 336; no edit made)

### Send path today (code inspection)
- `generation_pipeline.py:3169` `sent_images = tuple(images[item.blob_id] ...)` sends the stored original bytes. `blob_id` is the SHA-256 of those bytes.
- `generation_pipeline_runtime.py:972` `clients.reference.generate(prompt, references, ...)` then `reference_generation.py:630-672` `_prepare` only refuses: client decode ceiling `reference_generation.max_reference_pixels` (16,777,216) and `max_total_pixels`.
- FLUX listener `flux2_image_backend.py:153-157` refuses any reference above its own `source_max_pixels` (1,572,864 on 8 GB; 4,194,304 on H200). The client ceiling is larger than the listener cap, so an approved asset passes the client and fails at FLUX: `reference_pixel_budget_exceeded`.
- Correction path: `correction_pipeline.py:1361-1364` calls `cap_request_references` (`reference_downscale.py:350`) -> `cap_reference` (`:273`) -> `downscale_reference_png` (`:244`, Lanczos, lossless PNG, no crop, no upscale), and `SentReferenceRecord` (`:157`) records original/sent size, bytes and SHA-256. The cap is a `ReferenceCap` (max_pixels, size_multiple, max_decode_pixels, max_aspect_error) from the correction binding.
- Generation has no `ReferenceCap`, no sent record, and no uniform-size check (correction: `require_uniform_reference_sizes`).

### Smallest change that reuses it
A pure function in a new module outside the evidence scope (for example `generation_reference_send.py`) builds `ReferenceCap` from the generator binding and calls `cap_reference` per reference. It needs an `EditorReferenceBinding`; build the wrapper (or call `planned_reference_size` + `downscale_reference_png` + the record fields directly) rather than touching `reference_downscale.py`. Call it once at `generation_pipeline.py:3169`, before `_generate`. Result: sent bytes, one record per sent reference, and a refusal list.

### Records and hashes
- Unchanged (bind the ORIGINAL by `blob_id`): bundle, stored `reference` artifacts, `reference_trim` (digest over asset ids and allocations), `licence` (duties for reference assets), reference verification (runs on originals before send), VLM enhancer attachments.
- New: `record["reference_send"]` per sent reference: original/sent id, size, byte count, SHA-256, `max_pixels`, plus drops with a closed reason. Preflight `check_references` should also check sent == record count and recomputed digest.
- Open design point: acceptance `reference_items` (`generation_pipeline.py:3191`) uses originals; the candidate is judged against the full-resolution asset. I propose to keep originals there (the verdict compares to the approved asset, not to the downscaled copy) and to record that.

### Resume of stored jobs
- Reference artifacts are stored as original bytes and the downscale is deterministic (fixed Lanczos, PNG level 6), so a resume recomputes the same sent bytes. No stored field is rewritten.
- A job stored before the change has no `reference_send`. Candidates it already holds were generated with unrounded bytes. Proposal: resume refuses it with a closed code (`reference_send_unrecorded`) only if it already has candidates and any reference would change; otherwise it recomputes and records `reference_send`. Needs PM decision (Q3).
- `config_sha256` is checked only for `AWAITING_SELECTION` waits (`generation_pipeline.py:1856, 4731`); a new required profile field changes it, so those waits end `config_changed` after the profile edit.

### GPU requalification (scopes; read only, no GPU step)
- `tests/unit/test_evidence_hash_scopes.py` requires each evidence manifest to equal the import closure of its entry modules. `flux2_private_http.IMPLEMENTATION_FILES` (hashed by `implementation_sha256()`, compared at `:898`) lists `config.py`, `reference_generation.py`, `generation_registry.py`, `generation_references.py`, `reference_downscale.py`, `correction_pipeline.py`. It does NOT list `generation_pipeline.py` or `generation_pipeline_runtime.py`.
- Therefore: an edit to any listed file changes the digest, the FLUX http report goes stale, and `scripts/check_evidence_composition.py` fails until a live requalification. Edits confined to `generation_pipeline.py`, `generation_pipeline_runtime.py` and a NEW module that no scoped module imports leave the digest unchanged.
- The new profile fields (cap, size multiple, aspect tolerance) must live in a validated model. Today every candidate home is scoped: `ReferenceGenerationClientSettings` (`reference_generation.py:508`, scoped) and generator settings (`generation_registry.py`, scoped; `config.py` scoped). Putting them there means requalification. See Q1.
- `check_evidence_composition.py` was not run (it hashes full component sets). Not run, reason: read-only step.

### Knowledge-store scan (read only, mode=ro, project Python, no key touched, header-only decode)
- 85 asset heads: 70 approved/active, 15 pending_review/draft. All 85 blobs present; 84 RGB, 1 palette; none multi-frame; max 4096x2430 (9.95 MP, under the 16.7 MP client ceiling).
- Above 1,572,864 px (8 GB `source_max_pixels`): 37 of 85; of the 70 approved: 26 (37%).
- Above 4,194,304 px (H200): 4 of 85, all approved.
- Scratch: `.tmp/r3-gen-ref-downscale/scan/` (deleted at handoff).

### Unknowns, questions (ranked)
1. Config home: new required keys under `reference_generation` (client block, scoped, forces requalification) vs. a new generation-pipeline-level block in an unscoped file (no requalification). The cap must equal or be below the listener's `source_max_pixels`, which lives in another service profile and cannot be read by the orchestrator: the profile must state it and a test cross-checks the committed profiles. Which do you want?
2. Qwen-Image-2.1 generator: `qwen21_editor.py:636` has the same cap, but `reference_max_pixels` is unsupported for Qwen (`config.py:4017`). Scope FLUX only and keep Qwen as an explicit refusal with a recorded drop?
3. Resume of a pre-change job (see above): refuse only when it has candidates and a reference would change, or always refuse?
4. Acceptance against originals (my proposal) or against the sent bytes?
5. The sent set must share one size (correction rule, `reference_geometry_mismatch`). On generation, with 2+ references of different sizes, drop all but the first group with reason `reference_geometry_mismatch`, or refuse the whole send (job continues text-only, capped)? Dropping loses required references; I propose the text-only fallback with a cap reason, as for other send failures.

### Plan and checkable finish line
1. New module `generation_reference_send.py` (cap from binding, reuse `cap_reference`, uniform-size check, closed drop reasons, sent records).
2. One call at `generation_pipeline.py:3169` and a `reference_send` record field; no edit in `_prepare_prompt`.
3. Config: new required validated keys in every committed generation profile; missing/invalid refused.
4. Preflight `check_references` extended; docs once at acceptance.
5. Tracked tests: at the cap, cap+1, extreme aspect, EXIF, palette/alpha PNG, two sizes, pre-change resume, end-to-end hash binding, non-default cap, missing/invalid cap.
Finish line: focused tests green; no job reaches FLUX with a reference above the cap (asserted at the client boundary); every sent reference has a record whose digest equals the sha256 of the bytes handed to `generate`; Ruff + mypy once; 3-8 mutants; Configuration audit rows; the 26 approved oversized assets all plan to a legal size or a recorded drop.

Overlap with `r3-pf-fallback-20261022`: none planned in `_prepare_prompt`; the call site is `generation_pipeline.py:3169`, in the run method after `_prepare_prompt` returns.

## PM go and STOP (a covered file must change)

PM answers Q1-Q5 received (uncovered block; FLUX only; refuse resume only with candidates and a changed sent reference; originals for acceptance and verification; keep first-size references, drop the others as `reference_size_mismatch`, policy as a validated enum).
Correction to Step 0 Q1: a new profile key cannot live in an uncovered file. `GenerationPipelineSettings` is defined in `config.py:9173` and its registry base in `generation_registry.py:578`. Both are in `flux2_private_http.IMPLEMENTATION_FILES` (`:167`, `:448`), and also in `images_edit_served_evidence.py:212/453`, `qwen21_qualification.py:295/504`, `gemini_reference_smoke.py:297/350` and `embedding_live_smoke.py:47` (config only). `implementation_sha256()` hashes their raw bytes and `flux2_private_http.py:898` refuses a report whose digest differs. Any new required key (cap, size multiple, aspect tolerance, size policy) needs a field on a model in those files.
No source edit was made. Scratch removed. Waiting for the PM.

## PM option 1 received: progress log (update as work proceeds)

Decisions (PM): block `reference_send` required on `GenerationPipelineSettings` in `config.py`; no composition fix (PM schedules FLUX requal after merge); Q5 policy enum (`keep_first_size`, `send_none`).
Design notes:
- The settings model `GenerationReferenceSendSettings` is in `config.py`, not an uncovered module: `config.py` would import the new module and the closure test (`test_evidence_hash_scopes`) would then require the module in every manifest. The logic is in the uncovered `generation_reference_send.py` (not imported by any scoped module; closure test passed).
- Range: `size_multiple**2 <= max_pixels <= max_decode_pixels`, `max_pixels <= FLUX_REFERENCE_MAX_PIXELS` (1 MP, same as the correction cap, decision 59). Profiles: 1048576 / 16 / 16777216 / 0.02 / keep_first_size.
- Uses `planned_reference_size` + `downscale_reference_png` (not `cap_reference`, which needs an `EditorReferenceBinding` and caps at 1 MP in `ReferenceCap`/`SentReferenceRecord`).
- Orchestrator: plan runs in `_execute` before `_prepare_prompt` (survivors renumbered 1..N so the roster names what is sent); `run.record["reference_send"]` (+ `transmitted`); drops add cap `reference_send_dropped` (also in `CORRECTION_UNLIFTABLE_CAPS`); acceptance still judges ORIGINAL bytes of the survivors; `GeneratorLimits.reference_family` (None = hosted/doubles: unchanged behaviour).
- Resume: stored `reference_send` must re-derive to the same sha256 (`reference_send_changed`); pre-change job (no record) with stored prompt: refused `reference_send_unrecorded` if the plan drops any reference (the stored roster would name an unsent image) or if it has candidates and a reference would be downscaled.
- Qwen-Image: never resized; above the cap -> dropped `reference_downscale_unsupported`.
- Observed: the correction decode (`canonical_rgba8`) refuses EXIF orientation != 1, palette, alpha -> such a reference that needs resizing is dropped `reference_downscale_unsupported` (1 palette asset in the store, 268x188, will drop).
Done so far: config model + 6 profiles; module; orchestrator wiring; runtime `limits()` family; 307+368 existing focused tests green (incl. evidence-hash-scopes).
Superseded by the handoff below.

## Handoff (not committed; branch `r3-gen-ref-downscale-20261022`, base `20eb51fd`)

### Why the model is in `config.py` (deviation from "models in an uncovered module")
`GenerationPipelineSettings` is a `config.py` class and a required block must be a field on it. Defining `GenerationReferenceSendSettings` in an uncovered module would make `config.py` import it, and `test_evidence_hash_scopes` would then require that module in every manifest that lists `config.py`. So the model is in `config.py` (scoped; this is the PM's option 1) and all logic is in the uncovered `generation_reference_send.py`, which no scoped module imports (closure test green).

### Result
- Generation references to a self-hosted FLUX generator are planned by `plan_reference_send` before the prompt is composed: same `planned_reference_size` + `downscale_reference_png` as correction, cap/multiple/decode bound/aspect tolerance/size policy from `generation_pipeline.reference_send` (required, in six profiles). Left-out references get a closed reason (`reference_downscale_unsupported`, `reference_aspect_distorted`, `reference_size_mismatch`) and cap the job (`reference_send_dropped`, correction-unliftable).
- `record["reference_send"]` (schema `generation-reference-send-v1`): per sent reference original/sent size, bytes, SHA-256; per left-out reference the reason; `judged_against: original`; `transmitted`; digest. The bytes handed to the generator are verified against it just before the call.
- Acceptance and reference verification judge the ORIGINAL bytes of the sent references. `reference_trim`, licence, bundle, stored artifacts are unchanged (bind originals). Qwen-Image: never resized, above the cap is dropped. Hosted Gemini unchanged.
- Resume: stored record must re-derive (`reference_send_changed`); pre-change job refused (`reference_send_unrecorded`) only with candidates AND a reference that would be downscaled, or when the stored prompt names a reference that would now be dropped (my addition: the roster would name an unsent image).
- Preflight `references` check recomputes the digest and checks cap, multiples, one size, numbering, closed reasons and that sent+left-out = bundle assets; an older job without the record is `absent`.
- Q5: superseded by decision 447 (see "Decision 447 update" at the end): enum `keep_first_size | per_reference`, committed `per_reference`; `send_none` is retired.

### Checks (each run once on the final bytes unless noted)
- New: `tests/unit/test_generation_reference_send.py` (61 tests: cap, cap+1, extreme aspect, EXIF, palette/alpha, two sizes, anchor after a drop, Qwen at-cap, decode ceiling, non-default cap/multiple, determinism, Hypothesis property, hash binding unit and end to end, Q5 drop path, send_none, family None, binding-mismatch failure, resume x6, config missing/invalid/override, all-six-profile listener cross-check plus a synthetic over-cap refusal); preflight tests (+5) in `test_r3_e2e_preflight.py`; section list in `test_generation_pipeline_config.py`.
- Focused run before the last edits: 415 passed (new, preflight, pipeline config); earlier 307 + 368 existing tests green. Broad run on near-final bytes: `tests/unit/test_generation_*.py`, `test_evidence_hash_scopes.py`, `test_r3_e2e_preflight.py`, `test_config*.py`: 6743 passed. After the last edit (removed the `le=256` clamp on `size_multiple`; the range rule already bounds it): new tests, pipeline config, hash scopes, preflight: 508 passed. mypy re-run once after that edit: clean.
- Ruff format + check: clean. mypy (project config, 396 files): clean.
- Mutants (scratch copy `.tmp/r3-gen-ref-downscale/mut`, 10 + baseline): M1 Qwen at-cap and M3 verify-ignores-sha survived at first; two tests added; both now killed. M2, M4-M10 killed (send_none inverted; originals sent; acceptance on unsent bundle; unrecorded ignores drops; changed record accepted; loose range; cap not unliftable; anchor ignores drops). Baseline survived (valid).
- `not_run`: full suite (worktree rule), GPU and live FLUX, `check_evidence_composition.py` (in the worktree `runs/` is absent, so every row fails regardless; staleness below is from code inspection), Windows+Ubuntu CI, review.

### Stale scoped manifests (all because `config.py` changed; no other changed file is in any manifest)
| Manifest (file list) | Evidence it invalidates | Needed for the 8 GB FLUX generation route? |
|---|---|---|
| `flux2_private_http.IMPLEMENTATION_FILES` (:156) | FLUX http report `flux2-http-qualification.json` bound at `editor.services.flux2-klein.http_evidence_*` (dev.yaml:1298, r3-gen-8gb(.correction).example.yaml:1305/1313, linux-h200.yaml:736) | YES: `check_evidence_composition._http_report_required` validates it for the flux2-klein listener when references are enabled or the route binds it. |
| `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` (:162), `CAPACITY_ONE_...` (:502), `GLOBAL_EDIT_...` (:532) (the last two include the first) | served Images Edit reports (flux2-klein-images-edit, flux2-klein-global-images-edit, sdxl/qwen images-edit routes) | NO for generation (generation does not use Images Edit). Yes for the Images Edit/correction routes, so composition keeps failing on those rows. |
| `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` (:273; base and service lists do not contain `config.py`) | Qwen http report (qwen-image listener) | NO (Qwen/not FLUX); already stale since decision 280. |
| `gemini_reference_smoke.IMPLEMENTATION_FILES` (:180), `gemini_smoke._implementation_sha256` (:839) | Gemini editor/reference smoke reports | NO (hosted editor; no Gemini generation change). |
| `embedding_live_smoke._IMPLEMENTATION_FILES` (:38) | embedding live smoke (evidence only, bound in no profile) | NO. |
Not stale: FLUX base capability and service-concurrency lists (no `config.py`), SDXL lists.

### Requalification steps for the PM (FLUX generation route; GPU, off the agent machine rules apply, skill `gpu-live-run`)
1. Merge; GPU free, no `editor-serve` running.
2. `python -m image_correction.cli flux2-http-qualification --project-root . --config <profile> --route-id flux2-klein --prompt <p> --seed-a <a> --seed-b <b> --confirm-live` for each profile family that binds a FLUX http report (as in Round 3 step 06: dev/D, E, B, C). Take prompt and seeds from the previous 06 command in `runs/r3-gpu/20261012-132720/logs/` (not readable from this worktree).
3. Rebind `http_evidence_path` and `http_evidence_sha256` (tracked: `configs/dev.yaml`, `configs/evaluation/r3-gen-8gb.example.yaml`, `configs/evaluation/r3-gen-8gb-correction.example.yaml`, `configs/linux-h200.yaml` on the H200 host; ignored local profiles D/E/B/C).
4. `python scripts/verify_evidence_bindings.py --project-root . <profiles>`: failures 0.
5. `python scripts/check_evidence_composition.py --project-root . <profiles>`: the flux2-klein listener must read `OK ... +http`. Remaining failures expected: SDXL, Qwen and the Images Edit routes (steps 07/07b flux-images-edit and global edit are needed only to turn those green).
6. Then the e2e run can resume (`preflight_check` reports `reference_send` per job).

### Configuration audit
| Value or behaviour | Config path | Validation | Profile | Override test / refusal test | Class |
|---|---|---|---|---|---|
| Reference pixel cap | `generation_pipeline.reference_send.max_pixels` | `StrictInt`, 1..`FLUX_REFERENCE_MAX_PIXELS`, `size_multiple**2 <= max_pixels <= max_decode_pixels` | 6 profiles: 1048576 | `test_a_non_default_cap_and_multiple_are_honoured`, `..._block_is_accepted_and_reaches_the_pipeline` / `test_reference_send_refuses_invalid_values` (0, over, float, str, bool), `test_every_reference_send_setting_must_be_declared` | configurable |
| Cap vs listener `source_max_pixels` | profile cross-check | test only (the listener lives in another profile) | all 6 | `test_every_committed_profile_states_a_cap_its_generator_listeners_accept` / `test_the_listener_cross_check_refuses_a_cap_above_a_listener_bound` | configurable |
| Size multiple | `...size_multiple` | `StrictInt >= 1`, range above | 16 | same override test (32) / invalid (0, 2048) | configurable |
| Decode bound | `...max_decode_pixels` | `StrictInt`, `<= REFERENCE_IMAGE_PIXELS_LIMIT` | 16777216 | override (4194304) / invalid (below cap, over limit); `test_a_reference_above_the_decode_ceiling...` | configurable (upper limit artifact-bound: client decode limit) |
| Aspect tolerance | `...max_aspect_error` | `StrictFloat`, (0,1), finite | 0.02 | override (0.05) / 0, 1.0, nan, int | configurable |
| Size policy (Q5, decision 447) | `...size_policy` | enum `keep_first_size`/`per_reference`; missing refused | per_reference | both values tested (unit, pipeline, preflight) / `crop_to_first`, retired `send_none`, None refused | configurable |
| Generator family used | runtime `limits().reference_family` from the bound generator (no filename inference) | unknown family refused (`ReferenceSendBindingError`) | n/a | family None, flux2, qwen_image tested / unknown refused | configurable (derived from the binding) |
| `reference_send_dropped`, `reference_size_mismatch`, schema, `judged_against`, record key sets | source | closed sets checked by `reference_send_problem` | n/a | preflight tests | protocol-bound |
| `"flux2"`, `"qwen_image"` family tokens | `generation_reference_send.py` | match runtime `FAMILY_*` | n/a | tests | protocol-bound |
| `FLUX_REFERENCE_MAX_PIXELS` ceiling (1 MP) | `config.py` | same bound as the correction cap (decision 59) | n/a | over-limit refused | artifact-bound |
| Lanczos, lossless PNG | `reference_downscale` (reused) | unchanged | n/a | byte-equality test with `downscale_reference_png` | protocol-bound |
| Hidden defaults / defects | none found: `GeneratorLimits.reference_family=None` means "no plan" (hosted, doubles), not a deployment default | | | | |

### Risks and notes for the PM
- 1 MP cap loses detail on larger references (same tradeoff as correction, decision 59).
- A reference that needs resizing but is palette, non-opaque alpha or EXIF-oriented is left out (the correction decode refuses them); one palette asset in the store (268x188) fits the cap but is not a multiple of 16, so it is dropped.
- Left-out references make the job `completed_unverified` (cap); under the committed `per_reference` only an unresizable reference is left out.
- `config_sha256` changes with the new required block: awaiting-selection waits stored before the edit end `config_changed`.
- Mutant and probe scratch is deleted by the final cleanup step.

### Decision 447 update (PM: the "one reference size" premise does not hold for generation)
Which pipeline serves the generation route (code, this worktree):
- `flux2_image_backend.py:161-195` `reference_generate_batch` (generation with references, canvas none) calls `_regular_call(..., images=references)` at `:181`; `_regular_call` (`:305`) calls `select_regular()` (`:316`, defined `:201`) and `_load()`, whose regular branch loads `Flux2KleinPipeline` (`:226`) and refuses a pipeline with `mask_image` (`:232`). Plain generation (`generate_batch` `:369`, `images=None`) uses the same regular call (`:384`).
- The inpaint pipeline (`Flux2KleinInpaintPipeline`, `flux2_editor.py:858-968`) is loaded only by the native-mask edit path (`prepare_edit` selects regular only when the mask transport is NONE, `:213-214`). So the generation route is NOT the inpaint pipeline; no stop needed.
- Installed Diffusers 0.41.0.dev0 `pipeline_flux2_klein.py:766-784`: each condition image is processed at its own size (area capped at 1024x1024, floored to the VAE multiple, cropped only to its own floor); nothing forces the first reference's size. (Read from the installed source; not run on a GPU.)
Changes: enum is now `keep_first_size | per_reference` (`send_none` retired and refused); all six profiles commit `per_reference`; `plan_reference_send` applies the one-size rule only for `keep_first_size`; under `per_reference` each reference is downscaled on its own, keeps its aspect ratio, and none is dropped for its size. `reference_send_problem` (preflight) checks the one-size rule and the `reference_size_mismatch` reason only under `keep_first_size`. Tests: 62 in `test_generation_reference_send.py` (new per-reference unit and pipeline tests; the Q5 drop path and the unrecorded-resume drop test run with `keep_first_size`), 7 more cases in the preflight test. Docs: note, `configs/README.md`, `docs/generation-pipeline.md`.
`require_uniform_reference_sizes` (owned by the other branch): my path does NOT call it. Its call sites in this worktree are `reference_downscale.py:363` (inside `cap_request_references`, correction) and `images_edit_qualification.py:764`; I did not touch them or the inpaint hook. My own one-size rule is the `keep_first_size` branch in `generation_reference_send.py` (`plan_reference_send`, lines ~172-180); nothing for the merge to remove, and no overlap with that branch's files.
Checks after this update: first focused run after the code change (new tests, pipeline config, hash scopes, preflight): 508 passed, 1 failed (my new pipeline test used two 4:3 sizes that downscale to the same size; its third reference is now 3:2), then the new test file alone: 62 passed (the other three files were not re-run after that test-only fix); Ruff clean; mypy (project config) clean; mutants P1-P6 on a scratch copy (one-size rule always/never on, preflight rule always, mismatch reason allowed anywhere, retired value accepted, policy not checked) all killed, baseline survived. Scratch deleted. `not_run`: GPU, live FLUX, composition check, full suite.
Requalification: unchanged (same `config.py` change; the FLUX http report is the one the 8 GB generation route needs).

### Handoff labels
- **Current status:** implemented and CPU-tested, not committed, docs updated once (note `docs/note/R3-gen-ref-downscale.md` + index, `docs/generation-pipeline.md`, `docs/editors.md`, `configs/README.md`).
- **What was already done:** config block + six profiles, `generation_reference_send.py`, orchestrator wiring, `limits()` family, unliftable cap, preflight check, tests, Ruff, mypy, mutants, docs.
- **What the next agent must do:** review the delta (single pass, 112); PM merges and runs the FLUX http requalification above; PM decides the Q5 policy.
- **What must not be repeated:** the full suite in the worktree; re-running mutants M2, M4-M10; running `check_evidence_composition.py` in the worktree (no `runs/`).

## PM fix round 1 (on `6defee46`; not committed)

| Finding | Fix | Test |
|---|---|---|
| F1 P2 | `reference_send_problem` checks the size multiple only for `flux2` (the planner's rule); the cap check stays for all families | `test_a_qwen_record_with_a_size_that_is_no_multiple_passes_and_the_same_flux_record_fails` (preflight) |
| F2 | source already gave `None` for Gemini; now pinned | `test_production_limits_name_the_reference_family_of_each_generator` (flux2, qwen_image, Gemini None) |
| F3 | `cap`/`multiple`/`max_decode_pixels` need `type is int` and `>= 1`, `max_aspect_error` a float, family/policy/reasons are type-safe; a bad type gives `reference_send_malformed`; new `expected` argument compares all five settings with the loaded profile (`reference_send_profile_mismatch`); preflight passes `profile.reference_send` | parametrized bad-type test (no ZeroDivisionError/TypeError), `test_the_send_record_must_carry_the_loaded_profiles_settings` |
| F4 | cross-check globs every committed profile with `generation_pipeline`; exempt with reason: external SGLang example (no local listener), two overlay examples (partial, merged onto a base); a guard test pins the exempt set | `test_every_committed_profile_states_a_cap_its_generator_listeners_accept`, `test_the_exempt_profiles_are_exactly_the_ones_that_need_it` |

- Checks: focused run 588 passed; Ruff and mypy (396 files) clean, once.
- Mutants (scratch copy, focused tests, `-n 2`): baseline survived; Q1 multiple on every family, Q2 multiple never, Q3/Q4 `limits()` family, Q5 profile never compared, Q6 `isinstance`, Q7 positive check dropped, Q8 unhashable membership, Q9 profile not passed, P3 one-size rule always, P4 mismatch reason anywhere: all 11 killed. Older mutants M2, M4-M10 not replayed (lines unchanged).
- `not_run`: full suite (CI owns it), GPU/live FLUX run, `check_evidence_composition.py` (still fails by design, option 1; the FLUX http requalification above stays the PM's step).
- Scratch removed; nothing running.
