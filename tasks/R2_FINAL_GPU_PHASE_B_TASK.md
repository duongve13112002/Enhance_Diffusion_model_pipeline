# R2 final GPU batch, phase B: D2 live, B3 live and WP10 requalification

## Assignment

- **Host and agent:** Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium; skills `config-audit`, `gpu-live-run`, `handoff-report`).
- **Why a Claude agent under decision 135:** live GPU and service work on the Windows host, with process and port teardown outside the Codex sandbox, as in phase A. This is a PM decision pending user review.
- **Difficulty:** medium. Each part follows an existing documented procedure.
- **Authorization:**
  - Decisions 121, 127 and 131 allow the final GPU batch to run unattended. Keep one heavy job at a time, about 5 minutes of cool-down, and at least about 17.5 GB of free RAM.
  - Decision 107 allows D2 live on Windows, with at most 2 Gemini calls. The R2 Gemini cap is 50 calls.

## Objective

Phase A (`tasks/R2_FINAL_GPU_REQUAL_TASK.md`, Attempt 1) regenerated all 13 dev editor reports on the code-freeze commit and rebound `configs/dev.yaml`; this is commit `bea7ca7`. Phase B runs the three remaining live items against those bindings, in this order:

1. D2 live;
2. B3 live;
3. WP10.

Each part is independent. A failure in one part is recorded truthfully and does not stop the next part, unless it leaves the host unsafe (a process you cannot stop, or VRAM not back at baseline).

## Common rules

- **Preflight**, per the gpu-live-run skill:
  - record the `main` SHA and refuse to start unless `git diff --quiet HEAD -- src scripts configs` is clean;
  - take a baseline of VRAM, compute processes and listening ports.
- **Environment:**
  - Use the project `.venv` interpreter, with `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`.
  - Point `TMP`, `TEMP` and `TMPDIR` under `.tmp/final-gpu-b/`.
  - No installs and no downloads.
  - No network beyond loopback, except the D2 Gemini calls.
- **Local profiles:**
  - Config loading now requires `placement_planning` in every correction profile.
  - If you reuse or rebuild an ignored `configs/evaluation/*.local.yaml`, set `placement_planning: null` unless the part needs placement.
  - Record every local-profile change in your Configuration audit.
  - Never edit tracked profiles.
- **Secrets:**
  - Never open, list, print, hash or copy `.secrets/`.
  - Only project Python loads the Gemini credential at runtime.
  - B3 generates its own dummy credentials under its `.tmp/b3-*` run root.
- **Code defects:** make no source, test or contract change. A failure caused by a code defect stops that part. Keep its evidence and report the defect with proof: the file and line, the observed and expected result, and the command. Never relabel a failure as a pass.
- **Storage:**
  - Evidence goes under `runs/`, using each runbook's paths or a fresh `runs/r2-final-b/<UTC stamp>/<part>/`.
  - Scratch under `.tmp/final-gpu-b/` and the B3 run roots are deleted at the end; report the GiB reclaimed.
  - Never delete `models/`, `.venv/`, `.secrets/`, existing `runs/` evidence or ledgers.
- **Processes:** never stop a process you did not start. Every server, worker and subprocess you start must be stopped before you hand off. Prove that ports are free and that VRAM is back at baseline after each part.
- **Git:** no commit, no push and no broad `git status`. The PM integrates.
- **Heat:** at most 2 pytest workers.
- **The user is away:** never ask a question. Make the conservative, reversible choice and record it as "PM decision pending user review".

## Part 1: D2 live (at most 2 Gemini calls)

- **Runbook:** `tasks/R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md`, section "Exact PM live runbook (not executed)", around lines 1315-1353. Follow its steps 2-4 exactly. Step 1 (reviews and freeze) is already satisfied by the integrated `main`.
- Before you spend anything, report the ledger's existing reserved and completed counts through the project's own commands. They must leave room for 2 more calls within D2's 6 total and R2's 50 total. Otherwise stop: D2 becomes `not_run`.
- The provisioning step must succeed and report the expected instance before the spending command runs.
- Never repeat a call. Never delete a marker, namespace, ledger or witness. Never bind the D2 report, and never authorize a third call.
- If `configs/evaluation/d2-reference.local.yaml` lacks `placement_planning`, add `placement_planning: null` and record it.

## Part 2: B3 live

- **Read first:** `scripts/README.md` section "B3 cluster launcher", `tasks/R2_P6_B3_LAUNCHER_TASK.md` (behaviour and the accepted attempt's handoff), `docs/deployment.md` section 10, and `scripts/b3-launcher.example.json`.
- Run the dry run first.
- Then run the live launcher with `--confirm-live` and `--qualify-editor`, using an ignored local copy of the launcher settings with an explicit `qualification` block (source path and SHA-256, output directories, prompt). Take its fields from the documented contract only; never invent flags.
- The launcher owns its children and its run directory. Confirm afterwards that its report shows every child reaped, every port free, the GPU at baseline and its run root deleted.
- Record the report path and its SHA-256, the per-service boundary results, the concurrency result and the lease mode.

## Part 3: WP10 requalification (fresh job)

- **History to read:** `tasks/R2_WP10_VLM_RUNTIME_SETTINGS_TASK.md` from the section "WP10 re-qualification after decision 76 (2026-09-28, step 3)" to the end. Two earlier attempts failed:
  - attempt `-e` reached a support failure, because SAM was not started;
  - attempt `-f` / attempt 2 got a FLUX listener HTTP 422 `prompt_too_long`, because the FLUX chat-templated prompt is limited to 512 tokens.
- **Steps:**
  1. Rebuild `configs/evaluation/wp10-reauth.local.yaml` from the current `configs/dev.yaml`, under a new file name such as `wp10-final.local.yaml`.
     - Keep only the job-store and VLM evidence paths job-local.
     - Use `placement_planning: null`.
     - If the plan-review deadline is configurable, you may raise it in this local profile so that a PM review fits, up to 6 hours. Record the value.
     - Select an editor route that the current dev bindings qualify. Prefer the SDXL route, because FLUX's 512-token limit failed attempt 2. Record your reason.
  2. Start SAM, the selected editor and correction, and health-check all of them. Create a fresh durable job, and stop when it reaches `awaiting_plan_review`.
  3. Write the review packet as in attempt `-f`: the plan, the overlays, the bindings, an unconfirmed draft and exact registration commands.
  4. **Stop and hand back to the PM.** Your final message must include the packet path, the job ID, its deadline and the services left running, if any. Stop all services before handing back unless the deadline makes that impossible; in that case say so explicitly.
     - The PM reviews and registers the authorization (agent-reviewed under user delegation, decision 98), then resumes you.
     - Never register, confirm or approve the plan yourself.
- **After the PM resumes you:** start the services again if needed, then:
  - POST `plan-review` with the registered authorization and the current ETag;
  - poll the job to its candidate outcome;
  - assemble the verifier directory from the authentic candidate artifacts;
  - run `scripts/wp10_vlm_live_requalification.py stages` under a new label, then `qwen-concurrency-smoke`, then `manifest`;
  - stop everything.

  Do not call `candidate-review`. If the candidate fails, record the reason codes and stop; do not retry with a rewritten prompt.

## Acceptance criteria

- Each part ends as `passed`, `failed` or `not_run`, with its evidence paths and SHA-256 digests.
- Gemini spending is at most 2 calls, and is reconciled against the ledger.
- No process you started is still running, and no port is held. VRAM is back at baseline.
- Scratch is deleted, and the reclaimed GiB are reported.
- The Configuration audit has one row per changed local-profile or launcher-settings value.

## Configuration impact

- **Settings touched:** only ignored local files.
  - `configs/evaluation/d2-reference.local.yaml`, for the `placement_planning` key only, if needed.
  - A new ignored `configs/evaluation/wp10-final.local.yaml`, derived from `configs/dev.yaml`. The job-local store and evidence paths are configurable. `placement_planning: null` is configurable. The plan-review deadline is configurable, if changed. The editor route is configurable.
  - An ignored local B3 launcher settings file derived from `scripts/b3-launcher.example.json`. Its qualification paths, prompt and digests are configurable or artifact-bound.
- **Schema and source of truth:**
  - `src/image_correction/config.py` (RuntimeSettings, and the `placement_planning` required key);
  - the B3 launcher settings schema in `b3_cluster_smoke.py`;
  - the D2 smoke config schema.
- **Tracked profiles:** none change. `configs/dev.yaml` stays as phase A bound it.
- **Tests:** none required for the ignored local files. Each value is exercised by the live run that loads it, and its failure path is the loader's existing validation.

## Required handoff

Report:
- the result for each part;
- a checks table;
- the Configuration audit summary;
- the not_run items;
- **Current status**, **What was already done**, **What the next agent must do** and **What must not be repeated**.

Append it as "Attempt 1" to this file, and write a one-page copy to `.tmp/final-gpu-b-final.md`.
