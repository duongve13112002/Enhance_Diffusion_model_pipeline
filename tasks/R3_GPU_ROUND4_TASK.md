# R3-GPU-ROUND-4: the 8 GB window (Step 0 only)

Requirements R-254, R-255, R-261 (R-258 for the arm). Decisions 412, 413, 417, 419 (2A, 3B), 420, 280, 383, 365, 418, 386(3). Times local (UTC+7). Head at inspection `13673972` (STATUS head `83b728b8` plus the STATUS commit); worktree clean except the untracked empty root file `powershell`. Scratch `.tmp/r3-gpu4-s0/` (deleted). **Nothing was run on the GPU, no model loaded, no paid call, no download, no profile edit.** CPU-only read checks that I did run are named per row.

## Brief header (decision 336)

- **Goal:** one 8 GB window (laptop RTX 5070, 8151 MiB) that produces, per pre-registered job, a Qwen3.5-2B-arm result and a Haiku-primary-arm result, the S6/B5 cold-start reports, and the PM self-review (420); the user's blind labels come later (419(3B)).
- **Done check:** per-step finish lines below; every report under `runs/r3-gpu4/<stamp>/` or the cited arm run directory; VRAM back to baseline and no process left after each step.
- **Scope:** `tasks/R3_GPU_ROUND4_TASK.md` now; at execution also ignored local profiles, a create-only manifest under `configs/evaluation/`, evidence under `runs/`, rebound `configs/dev.yaml` evidence lines (tracked).
- **Run limit:** GPU only, one heavy model at a time (383); paid calls only after the user's per-run go (365).
- **Trivial:** no.
- **Ignored evidence paths:** `runs/claude-provider/call-ledger.sqlite3`, `runs/r3-gpu/**`, `data/knowledge/`, `data/requirement_experiment/`, `.tmp/local-profile-backup*/`, `.tmp/pm-state/local-profiles-patch-report.md`.

## Step 0

### 1. Findings that change the plan (evidence)

| # | Finding | Evidence | Consequence |
|---|---|---|---|
| F1 | The round-3 run profiles E, B, C and G (`configs/evaluation/r3-gen-8gb-e2e*.local.yaml`) **no longer exist** in `configs/evaluation/`; only copies remain in `.tmp/local-profile-backup/20261016/configs/evaluation/` and `.tmp/local-profiles/backup/`. | `find . -name "r3-gen-8gb-e2e*"` lists only backup paths; `git check-ignore` confirms the `*.local.yaml` rule; the 22-profile patch report does not list them. | Regenerate the run profiles from the tracked `configs/evaluation/r3-gen-8gb.example.yaml` with the runbook section 4 flips (tested by `tests/unit/test_r3_gpu_runbook_profiles.py`) plus the two overlays; never from the stale backups. |
| F2 | **Stale evidence is wider than the five scopes in STATUS.** At this head FLUX base, service, HTTP and Images Edit, SDXL base, service and Images Edit, and all Qwen reports no longer match their current hash scope. The FLUX base was FRESH at round 3 (`8e72327fb367`). | Table in section 2. `check_evidence_composition.py configs/dev.yaml`: 10 failures (4 listeners, 6 routes). `verify_evidence_bindings.py configs/dev.yaml configs/evaluation/r3-gen-8gb.example.yaml`: `failures 0` (bindings consistent, bytes stale). | The FLUX chain must be rerun before any e2e arm; the editor harness cycles (FLUX, SDXL) cannot start a listener on stale evidence. |
| F3 | The 8 GB service examples named in the S6 task cannot be used as committed: `vlm.example`, `embedding.example`, `editor-sdxl.example` bind GPUs 2, 3 and 1; `sam3.example` binds GPU 0. Single-GPU variants bind GPU 0. Four of the profiles need `.secrets/*-inbound.api-key` (and TLS for `vlm`, `sdxl`, `sam3`, `embedding` variants). | `grep gpu_ids / gpu_vram_budget_bytes` in `configs/services/*.example.yaml`; `*-b3-single-gpu.example.yaml` use `gpu_ids: [0]`. DINO and OCR profiles have `inbound_api_key_file: null`. I did not look at `.secrets/` (rule 2). | Use `sam3.example`, `vlm-b3-single-gpu`, `embedding-b3-single-gpu`, `editor-sdxl-b3-single-gpu`; Q4 below. |
| F4 | `data/knowledge/index/` is **empty** (round 3's active snapshot `snapshot-c2b8cfec...` is gone). | `ls data/knowledge/index` prints nothing; store files `knowledge.sqlite3*`, `blobs`, `candidates` exist. | Retrieval needs a new build and activation; Q2. |
| F5 | The 412 window has not started. | `runs/claude-provider/call-ledger.sqlite3` (read-only SQLite): 8 tables, **no `claude_arm_windows` table**, no `call-ledger.sqlite3.arm-412.witness` file; 311 reservations (planner 36, count 190, verification 75 + 3 `api_error`, concept_card 7), file last written 2026-10-15 15:17, so zero Claude calls today. | Window state before the first call: 0/40. |
| F6 | Free RAM at inspection **16.2 GB**, below the 17.5 GB the runbook requires before a FLUX step (round 3 started at 17.0 GB). GPU: 0 MiB used, 46 C, no compute apps. | `powershell Get-CimInstance Win32_OperatingSystem` and `nvidia-smi --query-gpu`. | Close other apps (the PM) or the step runner waits; recorded per step. |
| F7 | S6 harness needs a probe file per service, none exists; `runs/r3-svcres-s6/` does not exist. | `ls runs/r3-svcres-s6`: no such directory; `cold_start_probe.py` module doc (synthetic JSON, `"synthetic": true`). | A prep step writes seven probes (below). |

### 2. Answer 1: stale evidence at head `13673972`

Recorded values read from the evidence JSON; current values computed on the installed source by the scope functions (probe `.tmp/r3-gpu4-s0/cur.py`, import origin asserted to canonical `src`, `configure_language_data_root(Path("."))`). The composition check agrees independently.

| Scope (report bound in `configs/dev.yaml`) | Recorded | Current | State | Window action |
|---|---|---|---|---|
| FLUX base `flux-base-d` (`flux2_smoke`) | 8e72327fb367 | 1258a985f420 | STALE (was fresh in round 3) | requalify (FLUX only, 280) |
| FLUX service `flux-service-d` (`flux2_service_concurrency_smoke`) | f16aa34c4a26 | 03981477f66c | STALE | requalify |
| FLUX HTTP `flux-http` (`flux2_private_http`) | 03b6b991dcbe | e3eeaf6e2633 | STALE | requalify |
| FLUX Images Edit `flux-images-edit` (`images_edit_served_evidence`); global route placeholder `pending/flux-global-images-edit` | scope list differs | | STALE; global is a zero-digest placeholder | requalify if the edit flow runs (Q1) |
| SDXL base `sdxl-base` (`editor_smoke`) | 531ee34210d4 | 24c72935ac32 | STALE | **question Q3** (280 vs 418) |
| SDXL service `sdxl-service` | a9a8f9061b85 | 00cfcd92699c | STALE | Q3 |
| SDXL Images Edit | list differs | | STALE | `not_run` (280) |
| Qwen-Image base 1536, base 2048, service, HTTP, three Images Edit (`qwen21_qualification`) | 4dd222d6157b (base), 8e383e1df2e3 (HTTP) | b785d87d91ba (base), ce132d8b9e2e (HTTP) | STALE | none on this laptop (280); reported unqualified |
| Embedding live smoke (evidence only, bound nowhere) | 22e16f0d1169 (round 3) | f983041d60bb | STALE | rerun is cheap (30.6 s in round 3); optional |
| `gemini_smoke` | not located in `dev.yaml` | daf205cb7f13 | `not_run` (paid, needs a per-run go) | none |
| `gemini_reference_smoke` | | | `not_run` (paid) | none |

Round-3 pattern holds: a profile binds its own reports, B differs from E (frame size, reference switches), so the run profile is requalified under its own settings. Qualification of D (tracked `dev.yaml`) is a separate rebind for tracked consistency (round 3 did it; about 1 h more); the PM decides, it does not gate the arms.

### 3. Answer 2: arms and jobs

- **Pre-registered job list (proposal, Q1).** The 27 prompts of `data/requirement_experiment/note.txt`: 13 generation prompts (section II) and 14 edit prompts on the three sources in `data/requirement_experiment/generate_image/` (5 + 5 + 4, section III). The folder is a training and development set (decision 392), not the R-261 test set, so it is a valid pre-registration sample but its results claim no R-261 pass. 27 jobs leave 13 of the 40 calls for repairs and re-admissions (each job takes one merged call, plus one strict repair when the first reply fails, 413).
- **Both arms run exactly these 27 jobs** with the same seeds, same profile except the overlay, and are reported separately (never pooled; `vlm-arm.json`, summary `vlm_arm`, banner "not Qwen 2B evidence").
  - **(a) Qwen3.5-2B arm:** the generation profile with `merged_vlm.mode: on` and `configs/overlays/merged-concepts.example.yaml`; no Claude, `policy.allow_cloud` false, Gemini off. `run_generation_e2e.py` for the 13 generation cases (plan `r3-e2e-generation-plan/2`, `gemini_success_budget 0`), and for the 14 edit cases the edit plan (`r3-e2e-edit-plan/1`, in-process, `r3-gen-8gb-correction.example.yaml`-derived profile; the plan needs real `source_sha256`, the example holds zeros, driver refuses with `plan_source_digest_mismatch`).
  - **(b) Haiku primary arm:** the same profile plus `configs/overlays/claude-haiku-primary-arm.example.yaml` (`merged_vlm_primary` role, `max_window_calls: 40`, `repair_attempts: 1`, `sdk_max_retries: 0`, local attempts null, `candidate_check: structured_only`). Verification, count and placement stay on the profile's Qwen 2B; only the merged call (and its repair) moves.
- **Registration (create-only, then pin).** Write one plan per flow with the verbatim prompts, then `scripts/r3_e2e/register_arm_jobs.py --project-root . --plan <gen-plan> --plan <edit-plan> --decision 412 --output configs/evaluation/haiku-arm-jobs-20261017.json`; it prints `job_manifest_sha256` (the manifest holds only `mode` and prompt SHA-256, ceiling check 1..40, duplicate jobs refused). Pin path and digest in the Haiku profile (`claude.escalation.primary_vlm_arm.job_manifest_path`, `job_manifest_sha256`); replace the example placeholder `ac87de12...`. The runtime refuses a mismatching manifest or a job outside it before the ledger is touched.
- **Expected calls:** 27 minimum, 40 hard ceiling; if repairs exceed 13 the window ends with `claude_arm_window_exhausted` and the remaining jobs are failed arm jobs (reported, never silently re-run on Qwen).
- **Days (day caps 15 per host, 25 per key; 40 calls need at least 3 days):** D1 up to 15 calls (about the first 13 to 15 jobs), D2 up to 15, D3 the rest (at most 10). The Qwen arm and the S6 harness have no cap and can finish on D1; the Haiku arm resumes on each day after the user's per-run go (365). A day-cap refusal is `budget_exhausted` and leaves the window unchanged (task test row 5). Job order is fixed in the manifest so days are comparable.

### 4. Answer 3: S6/B5 live (cold-start harness)

`python -B -m image_correction.cold_start_harness` (`src/image_correction/cold_start_harness.py:936-1000`): per cycle starts the real `*-serve`, polls `/health` and keyed `/ready`, one synthetic probe request, reads `signals.cold_start`, keyed `POST /v1/drain`, then requires exit code 0 (`stopped_resident` 5 is no release), an empty process tree and GPU memory back within `--gpu-tolerance-mib`. A failed cycle stops the run. Exit codes: 0 complete, 1 incomplete, 2 refused (`refused: <reason>`), 130 interrupted. All flags are required (cycles 3, pause, startup, request, drain, kill timeouts, tolerance); `--confirm-live` required; HTTPS profiles need `--ca-bundle`. Report create-exclusive under `runs/` (`runs/r3-gpu4/<stamp>/s6/<service>.json`).

| Order (418) | `--service` | Profile | Port | Profile VRAM budget | Drain deadline | Blocker |
|---|---|---|---|---|---|---|
| 1 | dino | `configs/services/dino-dev-8gb.example.yaml` | 8092 | 6.0 GiB | 120 s | none (key null) |
| 2 | sam3 | `configs/services/sam3.example.yaml` | 8090 | 3.0 GiB | 300 s | inbound key + TLS in `.secrets/` (Q4) |
| 3 | embedding | `embedding-b3-single-gpu.example.yaml` (Qwen3-Embedding-0.6B in `models/embeddings/`) | 8093 | 6.0 GiB | 65 s | key + TLS (Q4) |
| 4 | vlm | `vlm-b3-single-gpu.example.yaml` (Qwen3.5-2B GGUF + mmproj) | 8443 | 3.0 GiB | 300 s | key + TLS (Q4) |
| 5 | editor `--service-id sdxl-editor` | `editor-sdxl-b3-single-gpu.example.yaml` | 8100 | 7.0 GiB | 480 s | stale SDXL evidence (Q3), key + TLS |
| 6 | editor `--service-id` read from the FLUX profile | profile derived from `flux2-klein-native-mask.example.yaml` | profile | profile | profile | stale FLUX evidence until step 2 |
| 7 | ocr | `ocr-paddle-dev-8gb.example.yaml` (PaddleOCR-VL under `models/ocr/`) | 8096 | 5.0 GiB | 300 s | none (key null) |

Expected VRAM: the profile budgets above are caps, not measurements; round-3 measured peaks are embedding 1.3 GB, VLM-only 2.2 GB, FLUX.2 6.1 GB, knowledge-embedding 1.7 GB. SAM 3, SDXL and OCR peaks are unmeasured on this host. Timing per cycle is unmeasured; harness pause and timeouts are chosen at run time (proposal: pause 120 s so the laptop cools, startup 600 s, request 600 s, drain = profile deadline + 60 s, kill 30 s, tolerance 256 MiB; **PM decision pending user review**). The three OCR local profiles moved to `unloadable/` are not used; the committed `ocr-paddle-dev-8gb` is. The release check is exit 0 only plus `gpu_returned`; also `nvidia-smi` after every service.

### 5. Answer 4: profiles per step

| Step | Profile | Status |
|---|---|---|
| FLUX chain | the run profile (F1, regenerated), and tracked `configs/dev.yaml` | regenerate; `doctor` and the composition check expected to fail until rebound |
| Qwen arm, Haiku arm (generation) | run profile = `r3-gen-8gb.example.yaml` + runbook section 4 flips (listener `images_generations: qualification`, `generation_pipeline.enabled`, client `request.mode: qualification`, enhancement `vlm`; the B flips when references are used, Q2) + `merged-concepts.example.yaml` (+ Haiku overlay for arm b) | regenerate; the backup E/B/G files only as a template |
| Edit flow | `r3-gen-8gb-correction.example.yaml` derived local | regenerate |
| S6 | table in section 4 | examples as committed; local copies only if Q4 requires |
| 22 patched local profiles (18 load) | `claude-vlm.local.yaml` (Haiku, key path only), `diacritics-restorer-wt`, `r3-concept-eval-gemma2-gpu-wt2`, `r3-ocr-o4-vlm`, collectors, preflight, sweep, wp8/wp9 | not on the path of the arms except possibly `claude-vlm.local.yaml` (not needed: the overlay carries the Claude block) |

Missing user values are listed as Q1 to Q5; I invented none. The OCR drain deadline of 1500 s for the three unloadable OCR profiles stays a user value and is not needed here.

### 6. Answer 5: order, time, safety

One heavy model at a time, all on GPU 0 (383); evidence `runs/r3-gpu4/<stamp>/` (steps `logs/`, `.samples`, `s6/`, `arms/`); the arm output directories named in the step lines. Runner: copy the round-3 `runs/r3-gpu/20261012-132720/tools/step.ps1` (VRAM, RSS, temperature samples; abort at 90 C; wait until below 60 C, up to 300 s; wait for 17.5 GB RAM), re-pointed to `r3-gpu4` (runbook section 3.4). Stop conditions: temperature 90 C, RAM below threshold for 300 s, any step exit other than the documented one, VRAM not back to baseline, a leftover process, or any refusal code in a paid-call step. Teardown after every step: stop only processes I started, by recorded PID (12), verify ports 8070/8090/8092/8093/8096/8100/8101/8443 free, `nvidia-smi` 0 MiB and no compute apps.

| Step | What | Estimate (basis) | Finish line |
|---|---|---|---|
| 0 | Prep (CPU): regenerate run profiles, 7 probes, plans, manifest, `doctor`, composition and binding checks, `gpu_preflight.py` for the e2e run kind | 1 to 1.5 h (agent) | `doctor` ok on each profile; manifest digest pinned; probes load via `read_probe`; step-1 composition shows only the expected stale rows |
| 1 | S6 harness, 7 services x 3 cycles | 2 to 3 h (unmeasured; cycle = load + probe + drain; pause 120 s) | seven reports `complete: true` or a named `failed` reason; VRAM 0 MiB after each |
| 2 | FLUX chain for the run profile: base, service, HTTP, Images Edit (+ global route if the edit flow runs); D only if the PM wants `dev.yaml` current | about 1.7 h per profile (round 3: 278 + 148 + 171 + 598 s run plus cool-downs); global route unmeasured | each qualifier exit 0; `verify_evidence_bindings` failures 0; composition: FLUX listener and route OK; evidence rebound |
| 2b | SDXL base + service (only if Q3 = yes) | unmeasured | reports bound; else `not_run` |
| 3 | Knowledge index build and activation (only if Q2 = yes; curator actions are the user's, never `set-pin`) | 20 min (round 3: build ~16 s) | `GET /index/status` active revision recorded; counts match the curator approvals |
| 4 | Qwen arm: 13 generation + 14 edit | about 2 h (round 3: p50 65 s, p95 145 s per generation job, +60 s cooldown; edit unmeasured) | driver finished; 27 case folders; run-summary sha recorded |
| 5 | Haiku arm over >= 3 days, <= 15 calls per day | 2 h compute spread over 3 days | per day: ledger delta equals the planned count; STATUS line logged |
| 6 | Blind batch (section 7), PM self-review, report | 1.5 h (CPU) | batch folder and report written |

GPU total about 9 to 11 h (estimate, Q-dependent); laptop cool-down is the 60 s inter-job cooldown plus the runner's below-60 C wait. The window starts only when WRITERS and S6 are merged (done) **and CI is green** (419(2A)): CI dispatch on `83b728b8` is still pending in STATUS, so the first GPU step waits for the PM's green signal.

### 7. Answer 6: outputs

- **Blind-label batch (419(3B)).** `scripts/r3_e2e/generate_label_page.py` takes a manifest per case with `generation_image_path` and `corrected_image_path` and `hidden_arm_identity.run_directory`; the generator reads `vlm-arm.json` and `run-summary.json` of that run and writes `vlm_arm`, `vlm_roles` to the private key; the unblinder reports each arm on its own (`scripts/r3_e2e/README.md:42-84`). Plan: one manifest per arm run, all 27 cases, blind page and key written under `runs/r3-gpu4/<stamp>/blind/` (public page and private key in separate directories, key not shown to the user). The A/B slots hold raw candidate versus final deliverable of one arm, so the user also sees the correction effect; the arm comparison needs the two arms' deliverables shown side by side. **Whether the page should show arm Q versus arm H directly or each arm against its own raw candidate is not defined by the tooling for this purpose; I propose each arm separately (what the tooling supports) and will not extend the tool in this task.** Images are only batched here; no label is produced by an agent.
- **PM self-review inputs (420), labelled PM review, never a judgement of record.** One per-job table, one row per (job, arm): `job id`, `arm`, `outcome` (`terminal.json` state, caps, `planner_attribution`), `failure stage and cause` (job `timeline`, closed `claude_*` or planner code), latency per stage (planning, enhancement, retrieval, generation, verification, correction from the job `timeline`; `timing.json` for VLM load, lease wait, rewrite call; edit: `stage_timings`) and full flow, VRAM peak (sampler `.samples`, 5 s; can miss shorter peaks, round-3 caveat), Claude calls and USD (`run-summary.json claude`), deliverable sha256. Then strengths, weaknesses and improvement proposals each citing a row; improvements follow Step 0 and review rules.
- **R-261 rows (measured here vs pending user labels):** intent met, false passes (system `completed` against the user's label), judge agreement, quality and preservation, cultural accuracy, messy-input drop: **pending** the user's blind labels (agreement and false-pass counts cannot exist before them). Automatic now: reference text and watermark leaks (the reference-leak and verification fields in each report), latency (stage and full flow, 8 GB reported, no H200 gate), outcome distribution and `completed_unverified` causes, planner attribution. The sample is a development set of 27 jobs; no gate status is a qualification (note `R3-haiku-primary-arm.md` "Known limits"); no threshold is relaxed.

### 8. Answer 7: paid-call accounting

- **Before the first call (read-only, F5):** no window (no `claude_arm_windows` table, no witness file), 0/40; today 0 calls; USD month `'2026-10': 100.0` credit in the overlay.
- **One root, one ledger.** Run from this checkout only; the arm is refused on another path (`claude.ledger.path` must be `./runs/claude-provider/call-ledger.sqlite3`; the `.arm-412.witness` file is created at first admission). Never delete the ledger or the witness (named residual).
- **Per day:** the PM prepares the day's run (jobs, expected calls <= 15, key total <= 25 including other roles, USD guard), asks the user for the go (365) in plain chat, runs, then reads the ledger read-only and logs the line below in STATUS (PM-owned file; I propose, I do not edit it).
- **Log line (proposed format; no existing format found):**
  `HAIKU-ARM 2026-10-DD go=<user message ref> day=<n>/3 calls_day=<k>/15 key_day=<k>/25 window=<used>/40 repairs=<r> sdk_retries=0 jobs=<ids done> refused=<code or none> usd_day=<x.xxxx> usd_month=<y.yy>/100 ledger_sha256=<12> witness_admissions=<used>`
  `usd_*` from `run-summary.json claude.after.usd`; `window` from the ledger count of non-cancelled arm calls.

### 9. Unknowns and failure modes

1. Stale-evidence probe uses private hash functions; the composition tool is the authority and agreed (all listeners FAILED). 2. FLUX Images Edit global route qualification (decision 300, step 7b) was never measured; if the edit flow needs it, time and success are unknown. 3. The edit flow on the 2B planner never ran end to end on this host (round 3 arm C stopped at `planning_requires_review`), so edit jobs may all end `not_corrected`; that is a result, not a retry trigger. 4. Round 3's blocker (2B planner `ledger_untrusted` on every prompt) may still hold or may be fixed by R3-PLANNER-CONTRACT and merged-VLM; unknown until run. 5. Windows `nvidia-smi` cannot report per-process VRAM (WDDM), so release is judged on board totals. 6. Free RAM below the 17.5 GB gate (F6). 7. HTTPS profiles need a CA bundle for `--ca-bundle`. 8. A hook blocked one of my heredoc commands once (no effect); a `.secrets` listing in a compound command was denied and not retried; nothing under `.secrets/` was touched.

### 10. Questions (ranked; each with a proposed answer)

1. **Job list and edit flow.** Register the 27 prompts of `note.txt` (13 generation + 14 edit, section 3), run both arms on all 27? *Proposed:* yes; the edit half also needs `source_sha256` for the three `generate_image/` files and the global-route qualification, so if you prefer, start with the 13 generation jobs (27 spare calls) and add the edit jobs in a second registered window only if a new decision allows it (a manifest is create-only and one window per decision).
2. **Concept references.** `data/knowledge/index/` is empty and the 16-keyword `database/` is not known to be in the store. *Proposed:* you (curator) import and approve the 16 keywords, then the index is built and activated (round-3 procedure, no `set-pin`, never by an agent's curator action); if you decline, reference coverage is `not_run` and the concept prompts still run as plain prompts (labelled in the report).
3. **SDXL cold-start cycle.** Decision 280 bars SDXL GPU requalification on this laptop, decision 418 lists SDXL in the S6 order, and the SDXL listener refuses stale evidence. *Proposed:* allow SDXL base + service requalification only (no Images Edit, no HTTP) as a narrow exception for the harness; otherwise the SDXL cycle is `not_run`.
4. **Keys and TLS for the harness.** SAM 3, embedding, VLM and SDXL profiles name `.secrets/*-inbound.api-key` and TLS files I may not inspect. *Proposed:* the PM confirms they exist (generated dummies, loopback only) and provides the CA bundle path for `--ca-bundle`; any missing one makes that service `not_run` rather than a derived profile.
5. **Paid runs.** *Proposed:* one go per calendar day with the exact call count (at most 15), Qwen arm first so both arms see the same jobs, Haiku arm on days D1 to D3; a repair counts (413).

### 10a. PM answers (decision 419 window; user away, conservative)

1. **Jobs:** all 27 `note.txt` prompts (13 generation + 14 edit) in ONE create-only manifest under decision 412; both arms run all 27. `note.txt` is a train/dev set (decision 392): diagnostic, **not the R-261 test set** (the report says so). Digests of the three `generate_image/` sources are computed for the edit jobs. The FLUX Images Edit **global-route qualification is its own step before the edit jobs**; if it fails, the edit jobs that need it are `not_run` with that cause (a result, not a retry trigger). Edit jobs ending `not_corrected` on the 2B planner are results.
2. **Concept references:** first a read-only count of knowledge-store records for the 16 `database/` keywords by curator state. Approved records exist: build and activate the index as round 3 did (no curator action, never `set-pin`, never approve). None approved: references `not_run` (the user curates; the PM asks), the Qwen arm still runs on plain prompts (labelled), and the **Haiku arm waits** for the PM's go so no paid call is spent without references.
3. **SDXL:** yes. Decision 313 limits the laptop ban to Qwen-Image only; requalify SDXL base + service (no Images Edit/HTTP unless a step needs it). Qwen-Image stays unqualified.
4. **Keys/TLS:** never inspect `.secrets/`. Start each service with its committed profile through project Python. If the project has a loopback dummy-credential/TLS generator used by the B3 single-GPU launcher, use it into a run-owned directory under `runs/r3-gpu4/<stamp>/` and point recorded local copies of the profiles there. A service that refuses to start for a missing key/TLS file is `not_run` with the refusal code, never a hand-made workaround.
5. **Paid calls:** decision 412 is the standing go: at most 40 arm calls (repairs count, 413), at most 15 per calendar day, Qwen arm first, one ledger root (this checkout). Before each day's Haiku batch send the planned call count and wait for the PM's "Haiku day N go"; log each day in STATUS (proposed line, section 8).

**Order and gates:** CPU-only prep may start now. **No GPU step until the PM sends "CI green".** Then: FLUX requal -> SDXL requal -> knowledge index (if Q2 allows) -> S6 harness in the 8 GB order -> Qwen arm 27 jobs -> FLUX global edit qualification before its edit jobs -> Haiku arm days. One heavy model at a time, GPU only, stop every process after each step, cool-down between long steps. Free RAM below the 17.5 GB gate: stop that step and report (never close user programs). Report after each step in about 6 lines; keep the progress note current. (Note on ordering: the edit jobs of the Qwen arm run after the global-route step, so the Qwen arm is two runs: 13 generation jobs, then the 14 edit jobs.)

## Progress note (kept current)

- 2026-10-17 prep started (CPU only). Window stamp for all evidence: `20261017-w4` (one stamp for the multi-day window; round 3 used a UTC start stamp). Evidence root `runs/r3-gpu4/20261017-w4/` (`plans/ logs/ s6/ arms/ blind/ tools/ evidence/`); derivation scripts and the store count are in `evidence/`.
- **Prep results (CPU, no GPU/model/paid call):**
  - Plans (verbatim prompts, list numbers and surrounding whitespace removed, typos kept; ids `req-gen-01..13`, `req-edit-a1..a5/b1..b5/c1..c4`): `plans/generation-plan.json` sha256 `2f5ab497...5493bd` (n 2, seed null, `gemini_success_budget 0`, deadlines/cooldown as the round-3 plan), `plans/edit-plan.json` `90b7eff4...e4069208` (policy copied from the tracked edit-plan example, provider `flux2-klein-images-edit`). Source digests: `co_gai_ao_dai.jpg` b9cc3ab1...0d7004 (550x825 JPEG, edit a1-a5), `be_trai.webp` 565f456a...0e10 (1300x1300 WEBP, b1-b5), `4_thieu_nien.jpg` c54ca2f8...1546 (936x623 JPEG, c1-c4). Both plans pass `read_plan` (edit digests verified) by way of `register_arm_jobs.py`.
  - **Manifest (create-only, 27 jobs, decision 412):** `configs/evaluation/haiku-arm-jobs-20261017.json`, `job_manifest_sha256` `b3c229f02c69db965844ed1227cbd5e191cba76851c6c1d80f7ab36aa05685c8` (untracked; the PM commits it). Not yet pinned in any profile (the Haiku profile is built after the PM's go, see "Open").
  - **Q2 store count (read-only SQLite, `evidence/knowledge-store-count.txt`):** 285 heads; source documents 39 = 24 approved + 15 `pending_review`/draft; 11 approved concepts. All titles are the e2e reference set (Penny-farthing, Balaeniceps, Basenji, Hanbok, Nyckelharpa, Upupa epops, ...). **Approved records for the 16 `database/` keywords: 0** (none pending either). Per PM answer 2: references for the requirement set are `not_run`; the Haiku arm waits for the PM's go.
  - Profiles (ignored locals, derived from tracked examples by exact-once runbook flips, both load with `load_runtime_settings`): `configs/evaluation/r3-gen-8gb-w4-gen.local.yaml` sha256 `704b4f0a...2bd1fe` (generation, flips E, no overlay yet), `r3-gen-8gb-w4-edit.local.yaml` `e6daea5f...ea21fa` (copy of `r3-gen-8gb-correction.example.yaml`). Both still bind the stale tracked FLUX/SDXL/Qwen evidence; rebind after the FLUX chain. Preflight profile `configs/evaluation/r3-w4-gen-pf.local.yaml`: `gpu_preflight.py --run r3_e2e_generation` -> **PREFLIGHT PASS** (output `preflight-gen.txt`; GPU lease/processes `NOT_CHECKED`, the CPU preflight loads no model).
  - Step runner `tools/step.ps1` (round-3 runner, re-pointed to `r3-gpu4`; logs now go to `runs/r3-gpu4/<stamp>/logs`; the 1800 s RAM wait replaced by PM's rule: below 17,500 MB free the step exits 11 without starting; PowerShell parse check 0 errors). Free RAM at the last read: **16,464 MB**, so the gate would stop a FLUX step right now (nothing closed).
  - S6 credentials (answer 4): the project generator is `b3_cluster_smoke.generate_material` (ephemeral CA, per-service leaf cert, `.secrets/<service>.{api-key,crt,key}` inside an owned scratch) plus `build_overlays` (writes per-service profile copies with `loopback_test_security: temporary_credentials_v1` and ports 18xxx). It is hard-wired to an owned scratch `.tmp/b3-<UTC>-<hex>` (regexp-asserted in `OwnedScratch.assert_run`), **not** `runs/r3-gpu4/`; certificates last 24 h, so material is generated at the S6 step, not now. Only SAM 3, embedding, VLM and SDXL are covered (single-GPU launcher profiles, GPU 0); DINO and OCR need no key; the FLUX listener ran keyless on loopback in round 3 (8101). **PM decision pending user review:** use that `.tmp/b3-*` scratch (project-local, retained for the step, profile copies recorded in `s6/`), because a `runs/` root would need a source change.

### 11. Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| What does the window count and which caps apply? | `docs/note/R3-haiku-primary-arm.md:18-25`; `claude-haiku-primary-arm.example.yaml:78-116` | raw | 40 non-cancelled arm calls under decision `412`; repair counts, SDK retries do not; day caps 15 and 25; one ledger path with a witness | documented |
| Is a window open now? | read-only SQLite on `runs/claude-provider/call-ledger.sqlite3`; `ls runs/claude-provider` | raw output | no `claude_arm_windows` table, no witness file | experiment (read-only) |
| How are jobs registered? | `scripts/r3_e2e/register_arm_jobs.py:1-80` | raw | create-only manifest of `(mode, prompt SHA-256)`, 1..ceiling jobs, prints digest | source-verified |
| What does the harness do and require? | `cold_start_harness.py:1-29, 415-570, 936-1000` | raw | cycle logic, fixed reasons, exit codes, required flags, `--ca-bundle` for HTTPS, release = exit 0 + GPU return | source-verified |
| Which services/profiles/ports/budgets? | `configs/services/*.example.yaml` grep | raw | table in section 4; GPU ids differ across examples | source-verified |
| Which scopes are stale? | `check_evidence_composition.py` on dev, `r3-gen-8gb.example`, `editor-sdxl`, `flux2-klein-native-mask`; `verify_evidence_bindings.py`; `.tmp/r3-gpu4-s0/cur.py` | raw output | section 2 | experiment (CPU, read-only) |
| Round-3 procedure, timings, caveats | `tasks/R3_GPU_ROUND3_TASK.md` | raw | step runner, FLUX chain timings, arm walls, 2B planner finding | documented |
| Runbook profile flips and preconditions | `tasks/R3_GPU_BATCH_RUNBOOK.md:1-135` | raw | flips, RAM 17.5 GB, 90 C abort, B vs E | documented |
| Blind page and arm labelling | `scripts/r3_e2e/README.md:42-101`; `tasks/R3_E2E_USER_JUDGEMENT.md` | raw | per-arm labelling by run directory; no pooling | documented |
| Job set and its status | `data/requirement_experiment/note.txt`; decision 392 | raw | 13 + 14 prompts; training set, not the R-261 test set | documented |
| Quality thresholds | CLAUDE.md section 10, decision 344, `docs/note/R3-requirement-experiment-assessment.md` | raw | thresholds; judge agreement needs user labels | documented |
| Decisions 280, 365, 383, 412, 413, 417, 418, 419, 420 | `tasks/DECISIONS_INDEX.md`, `tasks/archive/DECISIONS_INDEX-*.md` | raw | quoted in the brief and sections above | documented |

### 12. Configuration impact (for execution; no edit now)

Affected: run profiles (model families, endpoints, devices, VRAM budgets, workers, timeouts, retrieval mode, Claude overlay), job manifest path and digest, harness flags (cycles, pause, timeouts, tolerance), plan files (deadlines, cooldown, seeds), step-runner thresholds (90 C, 60 C, 17.5 GB). All are validated profile or CLI values or runbook-owned operator values; none is a source default. New source literals: none. Audit rows at execution: one per value above, each with the existing override and refusal tests named in `R3_HAIKU_ARM_TASK.md`, `test_cold_start_harness.py` and `test_r3_gpu_runbook_profiles.py`.

### Open (needs the PM; only affects steps after "CI green")

- **O1 concept source vs "plain prompts".** `merged_vlm.mode: on` is required for the Haiku arm and is refused without a `concepts` block; that block (`configs/overlays/merged-concepts.example.yaml`) calls the knowledge service concept route on 8092 with `.secrets/knowledge-correction.api-key`, which needs an activated index (`data/knowledge/index/` is empty). With zero approved records for the 16 keywords, "Qwen arm on plain prompts" can mean (a) `merged_vlm.mode: off` (the committed default; not comparable with the Haiku arm), or (b) `on` with an index built from the 24 already approved e2e records only (round-3 procedure, no curator action, concept candidates unrelated to these prompts, so no references attach). *Proposed:* (b) for both arms so the arms compare, labelled "no requirement-set references"; (a) if you prefer no knowledge service. The round-3 key names were `generation-retrieval.api-key`/`correction-retrieval.api-key`, the overlay says `knowledge-correction.api-key`; I will not look, a refusal code decides. Nothing was built or started.
- **O2 free RAM** 16.4 GB (< 17.5 GB gate); the FLUX steps will exit 11 until it rises.
- **O3 generation n = 2, seed null, edit policy as the tracked example, harness timeouts** are proposals, PM decision pending user review.

## Steps

(No GPU step started: waiting for "CI green".)

- Prep P1 (plans + digests, 27-job manifest): done, section above. Prep P2 (profiles, preflight, run layout, runner, store count): done. Next: wait for "CI green", then step 2 (FLUX chain) after O2 is resolved.

## Handoff

- **Current status:** Step 0 written; nothing started; scratch removed.
- **What was already done:** read round 3, the Haiku note and overlay, the S6 harness, the runbook, the job set; CPU read-only stale checks, ledger read, hardware read.
- **What the next agent must do:** get answers to Q1 to Q5 and the CI-green signal; then steps 0 to 6 in order.
- **What must not be repeated:** the stale inventory unless source changes first; no GPU step before step 0 finishes.
