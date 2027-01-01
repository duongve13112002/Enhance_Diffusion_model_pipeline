> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

# R3-GPU-BATCH run 2 (sonnet-gpubatch2) - report

Stamp `20261011-073448`; branch `r3-batch-20261011` at `83a2d69d` (planner fix included); no commits, no git writes, no Claude calls, `.secrets/` not opened. Evidence: `runs/r3-e2e-8gb/20261011-073549/` (arm A), `runs/r3-e2e-batch/20261011-073448-run2/` (listener logs, `vram.csv`, `e2e-status.txt`, Gemini driver logs), `runs/r3-e2e-gemini-smoke/20261011-074759/`, `runs/r3-gpu/20261011-073448/` (`logs/`, `chain-status.txt`, `tools/` with `step.ps1`, `e2e.ps1`, `sdxl.ps1`, rows 1-3 outputs). Times UTC unless marked local (local = UTC+7). Labels: GPU live; quality not judged.

## Step table

| Step | Command (summary) | Exit | Wall s | Peak VRAM MiB | Result | Evidence / digest |
|---|---|---|---|---|---|---|
| E2E arm A | FLUX listener (PID 59212) + `run_generation_e2e.py`, profile E, registered plan, 5 cases, n=2; local 14:35:48-14:45:43 | driver 1 (finished run, no case `completed`) | 595 | 3958 combined (`vram.csv`, base 0) | ran to the end; 4 `completed_unverified`, 1 `needs_review` | run `20261011-073549`; prompt file sha256 `470faa90...b5eb6d` matches |
| Gemini smoke | `run_generation_e2e.py`, Gemini profile, smoke plan (e2e-006, n=1) | driver 1 | 15.1 | n/a (cloud) | 1 successful call, `completed_unverified` | run `20261011-074759` |
| SDXL 1a | `01-sdxl-base-manifest` | 0 | 10.8 | 0 | pass | `sdxl-base-request-manifest.json` |
| SDXL 1 | `01-sdxl-base` | 0 | 179.0 | 7254 | pass (artifact marker now verifies) | `sdxl-editor-qualification.json` `21896360...b778` |
| SDXL 2 | `02-sdxl-service` | 0 | 161.1 | 7254 | pass | `sdxl-editor-service-concurrency.json` `b4706df4...b3aa` |
| SDXL 3 | `03-sdxl-images-edit` | 0 | 539.2 | 7254 | pass | `images-edit-capability.json` `975a76bc...8a4c` |

Rebind: rows 1-3 each rebound in `configs/dev.yaml` and ignored profile E (1 pair each). `verify_evidence_bindings` on D and E: `failures 0`. `check_evidence_composition` on D: sdxl listener OK, sdxl-images-edit route OK, flux and qwen-2048 OK; 3 failures remain, all Qwen 1536 (listener HTTP evidence, `qwen-image-images-edit`, `qwen-image-base-images-edit`): the accepted refusal, not rerun. After each SDXL row VRAM returned to 0 MiB with no compute apps.

## E2E arm A per case (profile E; driver wall 76.2 / 65.1 / 65.1 / 80.2 / 65.1 s)

| Case | State | Reason | Caps | Cands | vlm_load_s | gpu_lease_wait_s | rewrite_call_s | local_total_s | Planner evidence |
|---|---|---|---|---|---|---|---|---|---|
| e2e-001 | completed_unverified | candidate_unverified | ledger_untrusted | 2 (seeds 182, 183) | n/a | n/a | n/a | n/a | normal and repair both `incomplete_coverage`, same response hash; `planner_segment_not_atomic`, `trusted_ledger_incomplete`; 1 requirement; trusted false |
| e2e-006 | completed_unverified | candidate_unverified | ledger_untrusted | 2 | n/a | n/a | n/a | n/a | same pattern |
| e2e-022 | completed_unverified | candidate_unverified | ledger_untrusted | 2 | n/a | n/a | n/a | n/a | same pattern |
| e2e-027 | needs_review | candidate_needs_review (`new_issue_reported`) | none | 2 | 2.032 | 0.0 | 0.406 | 2.625 | normal `incomplete_coverage`, repair `succeeded`; 3 requirements; trusted true; enhancement reason `preservation_proven` |
| e2e-033 | completed_unverified | candidate_unverified | ledger_untrusted | 2 | n/a | n/a | n/a | n/a | same pattern as 001 |

- All 5 jobs name provider `qwen-requirement-planner`, model `qwen35-2b`; no `planner_identity_missing`, no `failure_evidence` (the run 1 failure is gone). Result reason codes of the capped four: `ledger_not_trusted_original`, `verification_failed_ledger_untrusted`, `capped_ledger_untrusted`; `pipeline_passed` false for all five.
- `timing.json` has no enhancement timing for the four capped cases (`enhancement_timing_present` false); I did not investigate why. e2e-027: lease acquire 2.06 s, server started, startup `ready`, timer none.
- Image notes (facts, not a quality judgement): 001 a closed tan leather notebook, a brass pen and a black pen, a steaming mug on a saucer (the prompt says "open" notebook); 006 a shallow bowl with three green apples; 022 a bench on a paved path under autumn maple trees, no person visible; 027 a hanging wooden sign reading BAKERY; 033 a player in mid-air with a ball at a hoop in an indoor court.
- Combined peak 3958 MiB at 14:38:45 local (run 1: 3442); base 0, end 0. I did not correlate stages to samples.

## Gemini smoke

Same scratch ledger `.tmp/gemini-generation-call-ledger-r3batch.sqlite3`; plan as registered (one case, one image). Driver summary: `successful_calls` 1, `remaining` 4, `unfinished_or_failed_calls_not_counted` 0. **Total successful Gemini calls so far: 1 of 5** (0 before). Case e2e-006: `completed_unverified`, caps `ledger_untrusted`, route `cloud`, wall 15.1 s, `deliverable.jpg` (landscape image: a speckled bowl with three green apples on a wooden table). Planner evidence identical to the local pattern (local 2B planner). Reference requalification and arm B: `not_run` (decision 257).

## Release checks (section 7)

VRAM 0 MiB (baseline 0); no compute apps; no listener on 8101/8092/8093 (a TIME_WAIT socket on 8101 right after the run was gone later); recorded PIDs 59212 (listener) and 13892 (sampler) gone; chain and driver processes finished; nothing I started is running. `.tmp/r3-gpu2` scratch deleted; `runs/` kept; the scratch Gemini ledger kept (it holds the success count).

## Deviations

- Run-2 step runner and e2e script are copies of run 1's with `.tmp\r3-gpu\` re-pointed to `.tmp\r3-gpu2\`; e2e batch directory suffixed `-run2`.
- SDXL rows 1a-3 ran via `tools/sdxl.ps1` (run 1 `chain.ps1` header and row lines, `Clear-Gpu` between rows; the manifest step has no `--confirm-live`, as in run 1's chain). Pre-sleeps 120 s instead of 300 s, after a 90 s idle.
- Host free RAM was 13.5-16 GB, below the runner's 17.5 GB gate, so `step.ps1` waited its 1800 s cap before rows 1a, 1 and 2 (chain wall 07:50-09:17 for about 15 min of GPU work). No admission refusal occurred. Another process holds RAM; I did not identify or touch it.
- E2E started 5 s after the VRAM check instead of a 120 s wait (GPU idle for hours); 100 s idle before the Gemini run.
- The Gemini plan is one image, so I stopped at 1 of 5 successes and did not add cases.
- The `doctor` result and the composition run for profile E were not captured (output cut at the pipe); `verify_evidence_bindings` was captured for both profiles, composition for D only.

## Handoff

**Current status:** e2e arm A completes on the 8 GB card with the planner fix: 5 of 5 cases produce 2 candidates, none passes; 4 end `completed_unverified` (`ledger_untrusted`: the 2B planner returns a non-atomic segment twice), 1 `needs_review`. Gemini smoke: 1 successful call of 5, same planner cap. SDXL rows 1-3 requalified and rebound in `configs/dev.yaml` (uncommitted) and profile E. Qwen 1536 HTTP/images-edit remain not requalified (accepted refusal). GPU released.

**What was already done:** everything above; evidence under the paths at the top.

**What the next agent must do:** (1) PM commits `configs/dev.yaml` (not profile E, not `data/`). (2) User judges the 5 + 1 images against the R3-E2E criteria. (3) PM decides whether the 4-of-5 `ledger_untrusted` rate needs the Claude Haiku escalation or a planner change; the enhancement stage ran only on the one trusted case. (4) Qwen 1536 rows need more free RAM and fresh output directories. (5) Re-run `doctor` on D and E and composition on E for the record.

**What must not be repeated:** the SDXL rows, the e2e or the Gemini smoke without a new decision (1 Gemini call used, 4 left under decision 257); the runner's RAM gate is released only by freeing host RAM, never by lowering the 16 GiB admission budget.
