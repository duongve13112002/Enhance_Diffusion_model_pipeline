# R3-GPU-BATCH run 1 (sonnet-gpubatch) - report

Stamp `20261011-025305`; branch `r3-batch-20261011`; no commits, no git writes. All steps GPU-live unless noted. Times UTC. Evidence: `runs/r3-gpu/20261011-025305/` (`logs/<name>.log` + `.samples`, `chain*-status.txt`, `tools/*.ps1`), `runs/r3-e2e-batch/20261011-025305/`, `runs/r3-e2e-8gb/20261011-055522/`, `runs/r3-e2e-gemini-smoke/20261011-060417/`.

## Step table (section 5 chain)

Exit code, wall seconds and peak VRAM are from each step's `logs/<name>.log` summary line. Report dir = `runs/r3-gpu/20261011-025305/<dir>`.

| Row | Step (log name) | Exit | Wall s | Peak VRAM MiB | Result | Evidence / digest |
|---|---|---|---|---|---|---|
| 3 | preconditions (WeeLLM pin f9330d1edf9c, import origin, VRAM 0, RAM 17.3 GB) | - | - | - | pass | chain-status.txt |
| 4 | profile E written (ignored local yaml) | - | - | - | pass | `configs/evaluation/r3-gen-8gb-e2e.local.yaml` |
| 5 | CPU preflight (doctor, verify bindings, composition, host-check) | - | - | - | pass (18 stale composition failures expected) | chain-status.txt |
| 1 | 01-sdxl-base-manifest | 0 | 10.8 | 0 | pass | sdxl-base-request-manifest.json |
| 1 | 01-sdxl-base | 1 | 24.5 | 0 | **fail** | `SdxlArtifactError` "artifact manifest marker does not match" (below) |
| 2, 3 | SDXL service / images-edit | - | - | - | not_run | follow row 1 failure |
| 4 | 04-flux-base (E) | 0 | 355 | 6098 | pass | flux-base; rebound D+E |
| 4d | 04d-flux-base-D (rerun under D) | 0 | 316 | 6098 | pass | flux-base-d |
| 5 | 05-flux-service (E) | 0 | 130.6 | 6098 | pass | flux-service |
| 5d | 05d-flux-service-D | 0 | 130.7 | 6100 | pass | flux-service-d |
| 6 | 06-flux-http (D, first) | 1 | 17.7 | 0 | **fail** | "FLUX resource admission evidence is inconsistent": D rejected the E-qualified base report |
| 6 | 06b-flux-http (D) | 0 | 149.7 | 6098 | pass | flux-http |
| 6e | 06e-flux-http-E (extra) | 0 | 157.2 | 6098 | pass | flux-http-e; E rebound only |
| 7 | 07-flux-images-edit | 0 | 528.5 | 6098 | pass | flux-images-edit |
| 8 | 08-qwen-base-1536 | 0 | 778.8 | 5238 | pass | qwen-base-1536x1024 |
| 9 | 09-qwen-service-1536 | 0 | 484.8 | 5432 | pass | qwen-service-1536x1024 |
| 10 | 10-qwen-http | 2 | 72.1 | 0 | **fail** | child `ResourceAdmissionError`: available host RAM below the 16 GB budget |
| 10 | 10b-qwen-http (rerun) | 2 | 52.5 | 0 | **fail** | same error; idle RAM was 18.07 GiB, so cause not fully explained |
| 11 | 11-qwen-images-edit | 2 | 57.1 | 0 | **fail** | `owned_child_setup_refused`; suspected same RAM admission, not proven |
| 11b | 11b-qwen-base-images-edit | 2 | 56.7 | 0 | **fail** | same |
| 12 | 12-qwen-base-2048 | 0 | 668.6 | 5398 | pass | qwen-base-2048 |
| 13 | 13-qwen-2048-images-edit | 0 | 686.3 | 5284 | pass | qwen-2048-images-edit |
| 14 | 14-embedding | 0 | 23.2 | 1252 | pass | embedding (vram_released true) |

New digests: the rebound paths and digests are in `configs/dev.yaml` (modified, uncommitted; PM commits) and in ignored profile E. `verify_evidence_bindings`: 0 failures on D and E. `doctor`: ok on D, E and the Gemini profile.

Composition on D: OK = flux2-klein listener, qwen-image-2048 listener, flux and qwen-2048 images-edit routes. FAILED = sdxl, qwen-image (HTTP evidence), sdxl/qwen/qwen-base images-edit routes. E: flux listener OK after row 6e.

SDXL root cause (CPU probe): the on-disk `models/editors/sdxl-inpaint-115134f3.../.artifact-manifest.json` lacks `weights_variant: fp16`, which R3-PREC commit 3312090a added to the tracked `configs/artifacts/sdxl-inpaint-115134f3...json`. Fix would rewrite the artifact marker in `models/`, which changes artifact identity. Not applied; PM decision.

## Peak VRAM (sampler)

E2E combined residency (FLUX listener + managed VLM, `vram.csv`): max 3442 MiB. Per-step peaks are in the table (max 6100 MiB). Baseline 0 MiB.

## E2E arm A (profile E, run `20261011-055522`, driver exit 1, 0 of 5 completed)

Wall 12:55:21-13:01:35 local. Labels: GPU live pipeline, quality not judged.

| Case | State | Reason | Caps | Driver wall s | vlm_load_s | gpu_lease_wait_s | rewrite_call_s | local_total_s |
|---|---|---|---|---|---|---|---|---|
| e2e-001 | failed | planner_identity_missing | none | 15.06 | n/a | n/a | n/a | n/a |
| e2e-006 | failed | planner_identity_missing | none | 10.03 | n/a | n/a | n/a | n/a |
| e2e-022 | failed | planner_identity_missing | none | 10.02 | n/a | n/a | n/a | n/a |
| e2e-027 | needs_review | candidate_needs_review | none | 85.14 | 2.563 | 0.0 | 0.391 | 3.125 |
| e2e-033 | failed | planner_identity_missing | none | 10.03 | n/a | n/a | n/a | n/a |

- e2e-027 had 2 candidates (seeds 182, 183), `pipeline_passed` false, `selected_unverifiable` true, planner `qwen35-2b`, enhancement reason `preservation_proven`. Image files exist in its case dir; I did not judge their quality.
- The 4 failed cases ended about 10 s after start with no candidates. `_planner_identity` (`src/image_correction/generation_pipeline_runtime.py:197`) raised because no planner attempt had outcome SUCCEEDED. **Why the Qwen3.5-2B planner attempt failed is unexplained**: job.json holds no planner-attempt detail, and I found no persisted planner or VLM log. Not retried.
- The registered prompt file hash matches (`470faa90...b5eb6d`).
- Arm B (references): `not_run`, no approved index (decision 257). Correction-on e2e: `not_run`.

## Gemini smoke (profile E + gemini block, `max_calls_total: 5`)

Run `runs/r3-e2e-gemini-smoke/20261011-060417`, driver exit 1, 06:04:16-06:04:31Z. Case e2e-006: failed, `planner_identity_missing`, `generator_route` cloud, about 10 s. **Gemini successful calls: 0** (0 unfinished or failed). No image. Same unexplained planner failure as arm A. Gemini reference requalification: `not_run` (decision 257).

## Release checks (section 7)

After the last run: VRAM 0 MiB (baseline 0); no compute apps; ports 8101/8092/8093 empty; recorded PIDs 61040 (listener), 24836 (sampler), 36256 (driver) gone; nothing left running. `.tmp/r3-gpu` scratch deleted. `runs/` evidence kept. `data/` is untracked, pre-existing (dirs from Oct 4+); the e2e run added a subdirectory there, not removed.

## Deviations from the runbook

- Chain split into `chain` to `chain9` (scripts in `tools/`) with non-fatal failures after row 10, so independent steps still ran.
- SDXL rows 2, 3 skipped because row 1 failed.
- Rows 4 and 5 rerun under D (`04d`, `05d`) because D rejects E-qualified evidence (runbook section 2 assumed otherwise).
- Row 6: first run failed, `06b` rerun passed. An intermediate rerun hit step.ps1's log-exists guard (my harness error; the command never ran).
- Extra `06e-flux-http-E` so E's FLUX listener composes; E rebound only.
- Row 10 rerun as `10b` (failed again). Rows 11 and 11b were not retried after the same family of failure.
- Cool-down before row 3 set to 300 s instead of the runbook's 0.
- Preflight RAM 17.29 GB was below 17.5 GB; `step.ps1` waited for it.
- Gemini profile built by `mk.py` from the gemini-generator overlay with ledger `.tmp/gemini-generation-call-ledger-r3batch.sqlite3` (a scratch file directly in `.tmp/`, separate from the deleted `.tmp/r3-gpu`).

## Handoff

**Current status:** FLUX (base, service, HTTP, images-edit) and Qwen-2048 (base, images-edit) and embedding are requalified under D; FLUX listener is also OK under E. SDXL, Qwen 1536 HTTP and the Qwen images-edit with refs/base routes are not requalified. E2E produced 0 of 5 completed; 4 cases failed at the planner and 1 reached `needs_review`. Gemini: 0 calls used of 5.

**What was already done:** everything above; `configs/dev.yaml` is rebound (uncommitted); bindings verify with 0 failures; GPU released.

**What the next agent must do:** (1) PM decides the SDXL marker (regenerate the on-disk manifest with `weights_variant: fp16` vs. re-download/re-verify the artifact). (2) Diagnose the planner failure (`planner_identity_missing`) with a CPU-side or single-case run that logs the planner attempt outcome; e2e-027 reached the planner but the other four did not. (3) Investigate the Qwen child RAM admission (rows 10, 11, 11b): idle RAM 18.07 GiB vs. 16 GB budget; check how the parent's and child's memory is counted. (4) Commit `configs/dev.yaml` and evidence references; do not commit profile E.

**What must not be repeated:** do not rerun the passing FLUX/Qwen-2048/embedding steps; do not rerun the e2e or Gemini smoke before the planner cause is known (it burns GPU time and Gemini budget accounting); do not use E-qualified reports under D (or the reverse); do not rewrite the SDXL marker without a PM decision.
