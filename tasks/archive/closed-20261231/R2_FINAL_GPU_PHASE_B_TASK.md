> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

## Completion report

### Attempt 1 (Claude Code, `sonnet-implementer-medium`, 2026-10-04)

Base: `main` 3fe5964 (`src`, `scripts`, `configs` clean vs HEAD before every live step). No source, test, contract, tracked-profile, install, download, commit or push. Interpreter: project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, project-local TMP/TEMP. Bash tool was unusable (ENAMETOOLONG), so everything ran through PowerShell and Write-tool patch scripts. Baseline before each part: 0/8151 MiB, no compute process, project ports free, about 19.5 GB free RAM.

#### Results

| Part | Result | Evidence |
|---|---|---|
| D2 live | **passed** (numeric metric), 2 Gemini calls, `reference_support` 0, `qualifies_route=false`, visual review: agent only | `runs/d2-reference/diagonal-two/gemini-reference-influence.json` SHA-256 `3a0a17ec4c956e4bb43d75edd564378494505b9a1a5a3060d4ace064b081baa9` |
| B3 live | **failed (code defect, Windows)**; no cluster boundary observed | final report `.tmp/b3l/reports/final-b-live-20261003T225603Z.json` SHA-256 `95258ecc5fce55d665e1f4df5e6d1e2e7935eda70bcd0621983877c60c780301` |
| WP10 | **failed at planning**; no job reached `awaiting_plan_review`; nothing for the PM to register | jobs `r2-wp10-final-20261004-a/-b/-c` (see below) |

**D2 detail.** Ledger before: instance `9181797ece45449f9fbe7c4296862881`, 1 completed `reference_evidence` row (D2 total 6, so 5 free); other roles unchanged (image_edit 4, planner 4 completed + 8 failed); R2 spend per STATUS was 1 of 50 for D2. `placement_planning: null` and the required `knowledge.api.curation_limits` block were added to the ignored `d2-reference.local.yaml`. Steps: `--host-check` (0 provider calls, codecs jpeg 8.0, pillow 12.3.0), `--provision-ledger` (reported the same instance), then the spending command with `--max-calls 2 --color-distance 0.08 --minimum-fraction 0.6 --minimum-ab-margin 0.4 --allow-cloud`: `passed=True, count=0, calls=2`. Ledger after: rows 1-3 `completed`, attempt count 1 each; used before 1, after 3; witnesses `call-2.json`, `call-3.json` plus `binding.json` under `.tmp/gemini-reference-diagonal-two-v1/`. Slot 2 comparison passed (margin 1.0). Agent visual review: the baseline candidate has yellow top-left and black bottom-right; after replacing reference 2 the bottom-right is red; the other quadrants are gray. This is consistent with reading the reference, not a general quality claim. Raw candidates retained: `candidate-baseline.jpg` (2d07c417...), `candidate-slot-2.jpg` (42527872...). No retry, no third call, nothing bound.

**B3 detail** (six launcher attempts; the report files are create-only, each is kept):
1. `20261003T223224Z`: `gpu_not_returned` before any child. The example profiles pin a four-GPU host (VLM `CUDA2`, embedding `CUDA3`, editor GPU 1); this host has GPU 0 only. Fix (local only): ignored single-GPU copies `configs/evaluation/b3-final-{vlm,embedding,editor-sdxl}.local.yaml` (index 0) and the editor copy rebinds phase A SDXL base evidence (the example binds pre-freeze evidence).
2. `223349Z` and `223823Z`: SDXL service concurrency evidence regenerated and passed (`runs/r2-final-b/<stamp>/b3/service/sdxl-editor-service-concurrency.json`), then `unexpected_exception`. Cause (traceback via a diagnostic wrapper): `qualification.poll_milliseconds: 40`, the documented example, is outside the qualifier's bound 50..5000. **Defect D-B3-1:** `QualificationSettings` accepts 10..1000 and `scripts/README.md` gives 40, but `images_edit_qualification.MIN_POLL_MILLISECONDS = 50` (line 209) refuses it. Fix (local): 100.
3. `224539Z`, `225112Z`, `225603Z`: the owned `editor-serve` exited at start-up with an empty log (`images-edit-failure.json`: `error_reason "the owned editor-serve exited"`). Diagnostic start of the identical command: `ManagedServiceServerError: inbound API key is unavailable` (`runs/r2-final-b/diagnostics/b3-trace.txt`, `editor-serve-diag.txt`). Root cause: `SecretLoader._validate_permissions` on Windows requires a restricted ACL; the launcher's `restrict_file_permissions` (`b3_cluster_smoke.py:213`) only acts on POSIX (`os.name == "posix"`), so its generated dummy keys inherit the `.tmp` ACL (`AU`, `BU` and other allow ACEs, verified with `Get-Acl .tmp`). **Defect D-B3-2 (P1 for the Windows live launcher):** reproduced; minimal fix is a Windows adapter that sets a restricted DACL (owner, SYSTEM, Administrators) on every generated key, with a test that runs the real `SecretLoader` on a key the launcher wrote.
   I stopped here as the brief requires; no ACL or system setting was changed and no scratch ACL hook was run.
Teardown per report: every child reaped, ports free, `gpu_returned: passed`, scratch removed (about 0.46 GB reclaimed per run). The launcher retains empty `runs/b3-*` and `data/b3-*` trees by design (six each), not deleted. `host_lease_cross_check: not_available_read_only_api` (documented). The per-service boundary, concurrency and lease results are `not_run` (no service started).

**WP10 detail.** Ignored profile `configs/evaluation/wp10-final.local.yaml` (SHA-256 `8c57641a0aa3c51b8c1858f5fec95078152f8d85612a43ad27105c2ac5a366d7`) = current `dev.yaml` with `placement_planning: null`, `correction.store.{database_path,artifact_root}` and `vision.reasoning_evidence.output_directory` under `runs/wp10-final/`, `candidate_policy.ordered_service_ids: [sdxl-images-edit]` (SDXL route, to avoid the FLUX 512-token refusal; `check_evidence_composition.py`: 8 OK, 0 failures), `job_timeout_seconds: 3600.0`. **Defect D-WP10-1 (P3):** the schema allows `job_timeout_seconds` up to 86400, but `correction_api_limits_from_runtime` builds `CorrectionApiLimits(max_deadline_seconds=...)` which refuses above 3600 (`correction_api.py:73`), so `correction-serve` fails with `correction_service_setup` for 21600; the plan-review window is therefore at most 1 h, not 6 h. Services started and healthy (editor SDXL 8100, SAM 8090, correction 8070). Fresh jobs `-a`, `-b` (this profile) and `-c` (unmodified dev planner block via `wp10-final-pl.local.yaml`, SHA-256 `faad4dd209b17174deb1a8bbff13030461befdaaf0609254caa2b906b236f914`) all ended `needs_review / planning_requires_review`: the planner made two Qwen3.5-2B calls (normal and repair, response SHA-256 `0fd844de116b44d54e20ae1000b47491b68261c39d927e06f9ecec33190a4240` in all six, 581 bytes, `finish_reason stop`), both `schema_failure`, `payload_validation`, code `binding_kind`; ledger `status needs_review`, `reason_codes [planner_incomplete]`, `requirements []`, no audit, no review bundle. The failure is deterministic and independent of my profile edits. The same tags-mug prompt reached a four-row plan on 2026-09-28 (job `-f`), so this is a planner/schema regression after that date or a code-freeze effect, not a runner problem. I did not rewrite the prompt or retry beyond the three diagnostic jobs. No plan-review, no authorization, no editor call, no candidate, no `stages`, `qwen-concurrency-smoke` or `manifest`: all `not_run`.

#### Checks

| Check | Result |
|---|---|
| `verify_evidence_bindings.py` on `b3-final-editor-sdxl.local.yaml` | 4 OK, 0 failures |
| `check_evidence_composition.py` on `wp10-final.local.yaml` | 8 OK, 0 failures |
| B3 dry run (`b3l/reports/final-b-dry-run.json`) | `dry_run_validated` |
| D2 host-check, provision, 2-call run | passed (above) |
| End state | no process started by me running; ports 8070/8080/8090/8100 and 18xxx free; GPU 0/8151 MiB; scratch removed |
| not_run | B3 boundary/concurrency/lease/jobs, WP10 plan review, candidate, stages, concurrency smoke, manifest, any pytest/ruff/mypy (no source change) |

#### Configuration audit (ignored local files only)

| Value | Path | Validation | Profile | Evidence | Class |
|---|---|---|---|---|---|
| `placement_planning: null` | `d2-reference.local.yaml`, `wp10-final.local.yaml` | loader requires the key | both | profile loaded; D2 and jobs ran | configurable |
| `knowledge.api.curation_limits` block (dev values) | `d2-reference.local.yaml` | required by schema | D2 profile | profile loaded | configurable |
| SDXL base/concurrency evidence path and digest (phase A) | `b3-final-editor-sdxl.local.yaml` | `verify_evidence_bindings.py` | editor copy | 4 OK; B3 consumed it | artifact-bound |
| GPU index 0 (VLM `server_device`/`server_gpu_devices`, embedding `device_ids`, editor `gpu_ids`) | `b3-final-{vlm,embedding,editor-sdxl}.local.yaml` | launcher GPU snapshot | copies | run 1 failed on index 1-3 absent, runs 2-6 passed baseline | configurable |
| `qualification.poll_milliseconds` 100, source, prompt, seed 7, strength 0.8, rounds 2, output dirs | `.tmp/final-gpu-b/b3-live.json` (copy kept in `runs/r2-final-b/diagnostics/`) | qualifier bounds (50..5000 refused 40) | launcher settings | real refusal observed | configurable |
| `correction.store.*`, `vision.reasoning_evidence.output_directory` | `wp10-final*.local.yaml` | project-root containment | both | jobs wrote under `runs/wp10-final*` | configurable |
| `candidate_policy.ordered_service_ids: [sdxl-images-edit]` | `wp10-final.local.yaml` | composition check | local | 8 OK | configurable |
| `correction.service.job_timeout_seconds` 3600 | `wp10-final*.local.yaml` | runtime cap 3600; 21600 refused | local | real startup refusal | configurable |

#### Current status
REVIEWING (D2 passed; B3 and WP10 failed on proven defects, host clean).

#### What was already done
D2 live is complete (ledger 3 of 6 for D2). B3 and WP10 evidence and diagnostics are under `runs/r2-final-b/` and `runs/wp10-final*`. Local profiles are ignored files.

#### What the next agent must do
1. Fix D-B3-2 (Windows ACL on launcher dummy keys), D-B3-1 (poll bound/README 40) and decide D-WP10-1 (schema `le=86400` vs 3600 runtime cap); then rerun B3 live with the single-GPU local profiles (adapt `profile_paths` and `poll_milliseconds >= 50`).
2. Triage the WP10 planner regression: Qwen3.5-2B returns the same 581-byte response for normal and repair attempts and fails `binding_kind` on the tags-mug prompt with the current `dev.yaml`; inspect `planner_schema_diagnostics.py` and the 2026-09-28 four-row plan for what changed. Then create a fresh job (the three jobs here are terminal) and a packet.
3. WP10 needs a new job id; the old authorizations do not apply (none were registered).

#### What must not be repeated
Do not respend D2 Gemini calls (3 of 6 used; never bind this report). Do not reuse job ids `-a/-b/-c`. Do not run B3 with the example four-GPU profiles or `poll_milliseconds: 40`. Do not set `job_timeout_seconds` above 3600.

#### Lessons learned
- The documented launcher example (`poll_milliseconds: 40`, four-GPU example profiles) does not run on this host: rehearse a real launcher run against the example before treating it as documented.
- A Windows-only secret ACL check is invisible to POSIX-shaped permission helpers: a file helper that is a no-op on `nt` needs a Windows test that loads the file through the real loader.
- A schema that accepts a value the runtime refuses (`job_timeout_seconds` 86400 vs 3600) surfaces only at service start; test the schema maximum through the real composition.
- Child processes with stdout on DEVNULL hide the refusal reason; capture stdout in diagnostics.

### Attempt 2 (phase B2, Claude Code, `sonnet-implementer-medium`, 2026-10-04 UTC)

Main at start `7af8432a2e08b08dddf75aca7f596878df64e279`; HEAD at the end `a062f30` (docs-only; `git diff --quiet HEAD -- src scripts` exit 0). The only tracked edit is the `configs/dev.yaml` rebind of the six stale keys (see `tasks/R2_FINAL_GPU_REQUAL_TASK.md` Attempt 2), 14 insertions and 14 deletions; `git diff HEAD -- configs` shows nothing else.

#### Part 1 (partial phase A requalification)
Done: six reports regenerated into `runs/r2-final/20261004-000830/`, `dev.yaml` rebound, both checkers exit 0, 28 dev-profile test files **1548 passed, 5 skipped** (host skips), serial, `--no-cov`. Details and digests are in the phase A record.

#### Part 2 (B3 live rerun): FAILED, `unexpected_exception`, a code defect outside this task's scope
- Setup: single-GPU profile copies; editor copy `b3-final-editor-sdxl.local.yaml` binds the valid first-run SDXL base (`ee567e3f...f6858a`) and service (`53a7d5c0...0f22`) evidence, identical to what `dev.yaml` still binds. Settings per round-1 with `poll_milliseconds` 100, two jobs, fresh output roots `runs/r2-final-b2/<stamp>/b3/` and create-only reports `.tmp/b3l/reports/final-b2-*.json` (copied to `runs/r2-final-b2/diagnostics/`).
- Dry run `final-b2-dry-20261004T015902Z.json`: `dry_run_validated`, exit 0, ports free.
- Live with `--confirm-live --qualify-editor`, five runs (1 unmodified, 4 with diagnostic wrappers, three of which perturbed the spawn path, see below): all `failed` / `unexpected_exception`; `gpu_returned` passed, ports free, `scratch_removed` true, board 0 MiB after each, no leftover process after the last.
- Observed progress: the launcher reaches and passes the **SDXL editor service concurrency stage** (it wrote `sdxl-editor-service-concurrency.json` plus three candidate PNGs, peak board 7256 MiB, about 190 s wall; this stage is the first GPU use). It then fails in the **owned Images Edit qualification** (`run_images_edit_qualification`, `--qualify-editor`): `images-edit-failure.json` reports `failed_check: execution`, `error_reason: "the owned editor-serve exited"`, `endpoint_probe_attempts 1`, `endpoint_last_probe: refused`, `gpu_peak_used_mib {"0": 0}`, process reaped. The qualification child's stderr log (`http/editor-serve.log`) is 0 bytes.
- Reproduction of the child's start-up (`runs/r2-final-b2/diagnostics/editor-serve-diag.txt`, wrapper `b3_traced.py`, run `20261004T020419Z`): started with the identical argv and `project_editor_environment(process_config)`, the child exits 2 with `ManagedServiceServerError: inbound API key is unavailable` raised from `_inbound_security` (`managed_service_server.py:158`, via `load_inbound_security`). This is the same message as round 1. Likely class: the qualification-spawned `editor-serve` does not receive the generated loopback inbound key or the credential context that the launcher-started services get, or the key file is not readable under that child (the Windows ACL fix covered the launcher children, not this qualification child). Not verified further; not fixed (out of scope: no source edits).
- Three diagnostic runs that redirected an owned child's stdout to a file changed behaviour (`...021126Z`: the service concurrency stage failed with callers not draining; `...021626Z` and `...022206Z`: `ValueError`, process not reaped by the harness, later killed by me). Those three reports are perturbed and must not be read as product behaviour. Only `...015902Z` (unmodified launcher) and `...020419Z` (a separate start-up probe run before the unmodified call) show the defect, both with `error_reason: the owned editor-serve exited`.
- Report SHA-256: `final-b2-live-20261004T015902Z.json` `d92d87c27535409207801d80d360563bf19f2a903834f714e2171431cee93a76`; `...T020419Z` `7fc40fb852e7d7ae6e17471c08cca7b2c114a63830773a9c176af286f63b23ca`; dry run `91533b1dc42698630f47e4cf59ac43260f5cde64db2fe1a36fdafa26388134bd`. Per-service boundary, concurrency, lease and children fields in the reports are `not_run` (the launcher aborts before the boundary stage); nothing beyond the SDXL editor service concurrency run is claimed.
- Proposed fix (for the PM, not applied): make the keyed qualification child receive the same generated credentials as the launcher children (check `listener_process_config` / `project_editor_environment` in `images_edit_qualification.py` against the launcher's secret provisioning in `b3_cluster_smoke.py` around line 977, and the `credential_context` path in `_inbound_security`), and add a Windows regression test that starts the qualification child with restricted-ACL dummy keys. Also make the child's stdout (the CLI prints `{"status":"failed","reason":"editor_service_setup"}` there) visible in `editor-serve.log`; today a start-up failure leaves an empty log.

#### Part 3 (WP10 fresh job): awaiting_plan_review, packet written
- Profile: `configs/evaluation/wp10-final2.local.yaml` rebuilt from the new `dev.yaml` (SHA-256 `97f6972e166c7e31a81e0b1da64ea6dae63c7bce3796673013528f5ddd00aa33`): `placement_planning: null`, job-local roots under `runs/wp10-final2/`, `ordered_service_ids: [sdxl-images-edit]`, `job_timeout_seconds 21600.0`. Both evidence checkers exit 0 on it. The older `wp10-final*.local.yaml` files stay for reference (their bindings are stale).
- Services started with `Start-Process` (SDXL `editor-serve` 8100, `sam3-serve` 8090, `correction-serve` 8070 owning managed Qwen), all healthy; job `r2-wp10-final-20261004-0231-b2` submitted at 02:31:33Z (202), planning took 22 s, state `awaiting_plan_review`, reason `reviewed_replay_required`, ETag `a90d3738a811b8cd7c9a9f93938b44d291222f80925684004de1742f1a897840`. **The planner binding fix works** (no `binding_kind` failure).
- **Deadline: 2026-10-04T08:31:33Z (15:31:33 Asia/Saigon).**
- Packet: `runs/wp10-final2/packet/` (README.md with exact commands, plan.json, support.json, decision.draft.json unconfirmed with reviewer `PENDING`, source.png, two overlays). SAM returned one candidate (score 0.9609375, 34186 px, the handle). Capability bound by the draft: `sdxl-qualified-0aad935ad9710dcda84905e8`. Nothing was registered, confirmed, approved or POSTed.
- Services stopped after the packet: all three PIDs (22472, 10556, 23548) killed with their trees, no `image_correction`/llama process, ports 8070/8080/8090/8100 free, board 0 MiB. The job and its store persist in `runs/wp10-final2/store/`; restart with the same profile to continue.

#### Configuration audit
Config impact: ignored local profiles only (`wp10-final2.local.yaml`, `b3-final-*.local.yaml` single-GPU copies) and the tracked `dev.yaml` rebinds. No source edits, so no new literal. Settings varied vs tracked defaults: B3 `poll_milliseconds` 100 (bound 50-5000 fixed upstream), WP10 `job_timeout_seconds` 21600.0 (allowed after the cap change), `ordered_service_ids [sdxl-images-edit]`, `placement_planning null`. Override tests: existing tracked tests (the PM's fixes carry their own); live evidence only for the SDXL route.

#### Current status
`BLOCKED` for B3 (code defect in the keyed qualification child); WP10 is `awaiting PM review`.

#### What was already done
Part 1 complete; B3 dry run valid; B3 live fails at the owned Images Edit qualification; WP10 job and packet ready; no service running.

#### What the next agent must do
PM: review the packet, write `decision.reviewed.json`, register, then `SendMessage` this agent (or a fresh one) to restart the three services, POST `plan-review` with the current ETag before 08:31:33Z, poll to the candidate outcome, run `stages`, `qwen-concurrency-smoke`, `manifest`. Fix the B3 qualification-child credential defect, then rerun B3 live once.

#### What must not be repeated
Do not rerun B3 live before the qualification-child fix (five failures; each costs about 3-4 minutes of GPU and a cool-down). Do not use `poll_milliseconds` below 50. Do not stop the services once started without recording PIDs.

#### Lessons learned
- Symptom: `images-edit-failure.json` says only "the owned editor-serve exited" with an empty log. Root cause: the keyed qualification child's start-up error goes to stdout, which the harness sends to DEVNULL, and stderr stays empty. Prevention: capture both streams of an owned child in its log.
- Symptom: a diagnostic that redirects a child's stdout changed the run (`ValueError`). Prevention: diagnose by reproducing the child's start-up command separately (as `editor-serve-diag.txt` does), not by patching the spawn path.

### Attempt 2b (fresh WP10 job after expiry, Claude Code, `sonnet-implementer-medium`, 2026-10-04 UTC)

Job `r2-wp10-final-20261004-0231-b2` expired at 2026-10-04T08:31:33Z before PM review. At PM request, with `main` `c965170` (src, scripts and configs unchanged; `git diff --quiet HEAD -- src scripts` exit 0), I started SDXL editor, SAM 3 and correction (all healthy, `configs/evaluation/wp10-final2.local.yaml` unchanged, SHA-256 `97f6972e166c7e31a81e0b1da64ea6dae63c7bce3796673013528f5ddd00aa33`) and submitted a fresh job `r2-wp10-final-20261004-1650-c` (same source and prompt; request `output_dir` `runs/wp10-final3/job-output`). It reached `awaiting_plan_review` in 23 s, ETag `7e3eedcdac29cb77d8c83de5988323c75f1a217985d406b78677e6efebc1513d`, **deadline 2026-10-04T22:50:10Z**. Review bundle SHA-256 `ea53c26cc03e6bbbaceeeed108746ea74981c80d7b31210e711234b346cdaa33`; audit plan SHA-256 `bfa863e06cd49165fb57818db14fac09f718f07fb17bb5f3e37b3fe4e34f8352` (identical to the expired job). Same SAM candidate (score 0.9609375, 34186 px). Packet: `runs/wp10-final3/packet/` (README, plan.json, support.json, two overlays, source, unconfirmed `decision.draft.json`, schema checked). Job artifacts live in `runs/wp10-final2/store/corrections/r2-wp10-final-20261004-1650-c/` (shared store). Nothing registered, confirmed, approved or POSTed. B3 was not rerun (separate fix task).

Services stopped (PIDs 6708, 37264, 16772, trees killed): no `image_correction` process, ports 8070/8080/8090/8100 free, board 0 MiB. Logs in `runs/wp10-final3/logs/`. Scratch `.tmp/final-gpu-b3` deleted.

### Attempt 2c (WP10 plan-review POST, candidate, stages, concurrency and manifest, Claude Code, `sonnet-implementer-medium`, 2026-10-04 UTC)

Job `r2-wp10-final-20261004-1650-c`, authorization `auth-r2-wp10-final-20261004-1650-c` (registered by the PM, agent-reviewed under user delegation, decisions 98 and 141; not a user visual review). Profile `configs/evaluation/wp10-final2.local.yaml` unchanged.

- **Services** (SDXL editor, SAM 3, correction) restarted in that order at 16:53Z, all healthy. GET gave ETag `7e3eedcd...513d`; `POST plan-review` returned 202 (`candidate_queued`, version 5). The candidate ran in 76 s and the job reached **`awaiting_candidate_review`** (reason `candidate_review_required`, ETag `6c330297f63c95c63e6a3aa387b5b128a20047fc346f75e70c808b5635db7996`, version 7). `candidate-review` was never called; the job stays in that state.
- **Candidate outcome (GPU live): `not_completed`**, reason codes `mandatory_visual_failure`, `mandatory_requirement_failed`, `mandatory_preservation_failed`. Technical report of the composite final: `passed` (outside-support mismatch 0 pixels, 34183 pixels changed inside the 34186-pixel support). Raw candidate changed 98.9 percent of the pixels outside the support (the SDXL Images Edit route regenerates the whole canvas; the deterministic composite restores them, `editor_outside_preservation_claimed: false`). The visual inspection by me (images below) shows that **the handle did not become red**: the handle in both raw and composite stays white or light gray with slightly altered geometry, and the composite shows faint seam outlines around the handle. The Qwen3.5-2B verifier said `reject`: `red handle` violated ("gray, not red"), and it also marked `wooden table` and `soft window light` violated ("gray"), which is wrong against the images (a verifier false negative on the preserved requirements). Not retried and no prompt rewrite, as instructed.
- **Candidate images** (all under `runs/wp10-final3/verifier/`): `final.png` (composite, SHA-256 `cc2f99219b4eea6ba24031097a13de1bf60e4674a259c95920c013b7bd09f464`), `raw.png` (raw SDXL candidate, SHA-256 `049f78df596e57452c35514d0de9c70d77d8e218a59525572bceb3d7efe53516`), `source.png`, `mask.png` (support mask `ba2faaafba4a...`). Job store copies: `runs/wp10-final2/store/corrections/r2-wp10-final-20261004-1650-c/` (`raw_candidate-*.blob`, `composite_candidate-*.blob`, `final_report-*.blob`).
- **Verifier directory**: the job store keeps no `EditRequest`, so `runs/wp10-final3/verifier/` was assembled by `mk_verifier.py` (scratch, deleted) as follows. `edit_request.json` was rebuilt by the production `assemble_correction_pipeline_input` from the stored reviewed authorization with the stored SAM response replayed; the request ID (`edit-bfa863e06cd49165fb57818d`), capability ID (`sdxl-qualified-0aad935a...`) and mask SHA-256 match the job's stored provenance. `raw.png`, `final.png`, `mask.png` and `source.png` are the stored blobs (hashes verified). `pipeline_result.json` holds the editor result, composite provenance and technical reports copied from the stored `final_report`. This is a reconstruction of the pre-editor request, not a stored artifact.
- **`stages`** (label `tags-mug-final3`, `--confirm-live`, GPU live, managed Qwen): exit 0, `runs/wp10-final3/stages/tags-mug-final3/summary.json` SHA-256 `c203f113f169a8e2aeac963b7ef084baa7c82e2c86f4743f69b1411f8beeb316`, planner and audit status `awaiting_review` (`reviewed_replay_required`, the expected gate under `review_required`), 4 requirements, audit plan SHA-256 `bfa863e0...f8352` (identical), verifier `completed` with `reject` (`OBSERVATION_VERIFY_V02`), wall 21.5 s, peak board 2340 MiB, 4 VLM completions, cleanup errors none, board 0 MiB before and after. VLM evidence records are under `runs/wp10-final2/vlm-evidence/` (shared profile root).
- **`qwen-concurrency-smoke`** (GPU live, `source.png` and `final.png`): `passed`, 2 parallel slots, overlap 4.20 s of 4.24 s concurrent wall, service stopped; `runs/wp10-final3/qwen-concurrency/qwen-concurrency-smoke.json`.
- **`manifest`**: `runs/wp10-final3/evidence-manifest.json` (SHA-256 `c30f9e9fa7d8a76cbac982949f7ca68da9756281ed06844467637d9d0da3f6b0`), 42 files bound, 0 VLM calls bound (the VLM records live outside this output root; the 4 stage completions are in `summary.json`).
- **Teardown**: editor, SAM, correction trees killed before `stages` (PIDs recorded in `runs/wp10-final3/logs-c/pids.txt`); no `image_correction`, `llama-server` or `editor_worker` process, ports 8070, 8080, 8090 and 8100 free, board 0 MiB, scratch `.tmp/final-gpu-b4` deleted.
- **Configuration audit**: none changed (no source, test, contract or tracked config edit); settings used are the ones listed in Attempt 2.
- **Lessons learned**: a scratch script named `inspect.py` shadows the standard library (the script directory is `sys.path[0]`); name scratch scripts distinctively.
- **Current status**: `TESTING` (WP10 evidence complete; candidate `not_completed`, an SDXL edit-quality result for the PM). **What the next agent must do**: review the images, decide whether a candidate-review decision is wanted (not called), and integrate `runs/wp10-final3/`. **What must not be repeated**: do not rerun the plan-review POST for this job (it is past `awaiting_plan_review`); do not rewrite the prompt or retry per the instruction.

## Attempt 3 (phase B3)

Agent: Claude Code, `sonnet-implementer-medium`. SHA `a6b0bdcfcadda9a2c7d1454715f72fa01d5f4b46`; `git diff --quiet HEAD -- src scripts` exit 0. Phase A partial requalification is recorded in `tasks/R2_FINAL_GPU_REQUAL_TASK.md` (Attempt 3).

- **Dry run** `20261004T215022Z`: valid. Single-GPU local profile copies updated to the new bindings (the editor copy binds the valid first-run sdxl reports, equal to `configs/dev.yaml`).
- **Live run** (`--confirm-live --qualify-editor`), one run, no retry used: result `failed`, reason `owned_child_setup_refused`, correction child only. Wall 539.5 s, peak 7256 MiB, min free RAM 10.5 GB.
  - Passed: SDXL editor service concurrency (`runs/r2-final-b3/20261004T215022Z/b3/service/sdxl-editor-service-concurrency.json`, SHA-256 `d54f2ab71c50dbec3f7754daeb5346e5201ff0a1fb0828dd9f91bb787e8194b7`); owned Images Edit qualification (`.../b3/http/images-edit-capability.json`, SHA-256 `9e06f809b024fa397f5a0417f74080356abb9bb2b812f494830dadfa14458ebe`).
  - Editor, SAM 3, VLM, embedding and knowledge: correct key, TLS verified, plaintext refused, wrong key refused; editor, sam3 and vlm `idle_lease` passed; embedding 191 samples.
  - Correction: `correct_key` false, `not_run`. No jobs submitted.
- **Proof (new per-child diagnostics):** `runs/b3-20261004t215050-3a7f025d11056dfd/correction.log` holds `child_started`, `owned_child_setup_refused`, `child_output_redacted`; the other five logs hold `child_started` and `child_output_redacted` only. This confirms the PM fix: PowerShell now resolves and the failure is classed as a setup (not credential) refusal, but the log is redacted to the phase name and does not name the exception.
- **Open cause (unverified):** the correction child's setup rejects something in the launcher-built correction overlay. The tracked example profile loads standalone on CPU and its placeholder Images Edit evidence is invalid by design, so the suspect is the overlay's rebound `editor-images-edit` route evidence (identity or hash scope) or another correction composition check. A CPU reproduction of `correction-serve` setup against a rebuilt overlay (or an unredacted setup reason in the log) is the next step; I did not patch the spawn path or retry.
- **Teardown:** all six children reaped with trees, ports 8070, 8080, 8090, 8100, 18070, 18080, 18090, 18092, 18093, 18100, 18443 free, board 0 MiB, no project python, llama or editor process; launcher scratch removed (491,856,699 bytes).
- **Retained evidence** (`runs/r2-final-b3/diagnostics/`, SHA-256): final-b3-live-20261004T215022Z.json `4c452bcf4446251757bc849af1255f71a42a6656e64275b501ac06c117e3a84d`; final-b3-dry-20261004T215022Z.json `cb11be8ada0cc954bad2b736dc916e58bc8dd3820d1566ed8f52f66690c0dadb`; b3-live.json `9a0175f1c0d11c66c733450d7a9650a4d52eb7b0f4f3b69e45fa2a7523c4222b`; b3-live-summary.txt `f78e7fc6e805b2921e8da1b9bda0614384b28427d56d59a3cef4e8dea4a067a2`; child-logs/correction.log `e76eb10f04a3309c5b5780bac4559def62612a7454030d1783d9f346b8e3dea3`.

Configuration audit: no source or profile value changed beyond the `configs/dev.yaml` rebinds (artifact-bound). not_run: B3 jobs stage, retry (budget used), WP10.
Labels: Current status: B3 blocked at the correction child setup; qualifier stages pass. Done: requalification, one live run, diagnostics. Next: fix or expose the correction-child setup reason, then one B3 rerun. Do not repeat: phase A regeneration or the qualifier stages.

## Part 3: B3 final live rerun (2026-10-06, Claude Code, `sonnet-implementer-medium`)

Base: HEAD `f398d2b` at start (B3 correction-child fix `e5937a5` merged); `git diff --quiet HEAD -- src scripts configs` clean before and after (HEAD later moved to docs-only `6fe6b52`). No source edit, no commit, no `.secrets/` access. Interpreter: project `.venv`, `PYTHONNOUSERSITE=1`, project-local TEMP/TMP.

### Preconditions (read-only)

- `check_evidence_composition.py configs/dev.yaml`: failures 0. `verify_evidence_bindings.py` on `configs/dev.yaml` and the three single-GPU local profiles (`configs/evaluation/b3-final-{vlm,embedding,editor-sdxl}.local.yaml`): failures 0. The nine dev reports requalified at `4f1d763` are bound; the editor copy still binds the first-run SDXL base and service evidence, which verifies. No requalification was needed. The launcher generates its own service-concurrency and Images Edit qualification evidence in each live run, so that is not a precondition.
- Inputs: the earlier job envelopes had been deleted with their scratch, so `.tmp/final-gpu-b6-make.py` rebuilt two `correction-job-v1` envelopes under `.tmp/final-gpu-b6/b3-inputs/` from the stored tags-mug request of WP10 job `-1650-c` (same source, sha256 `61188190...b171eb9`, `allow_cloud` false, no references), validated through `CorrectionJobSubmissionEnvelope`. The launcher makes the request and idempotency identities unique. Settings `.tmp/final-gpu-b6/b3-live.json` (sha256 `941647a3f374990972be61f02a48de97c79a6d8af92c7a1fab67448ef8f5c65f`) copy the phase B3 settings with new output roots `runs/r2-final-b3r/20261005T220556Z/b3/{http,service}` and report path `.tmp/b3l/reports/final-b3r-live-20261005T220556Z.json`; `poll_milliseconds` 100 (>= 50), single-GPU profile paths, `job_count` 2.
- Dry run (same settings, own report path): `{"outcome": "dry_run_validated", "reason": null, "scratch_removed": true}`, exit 0.
- Host before the run: VRAM 0 MiB, free RAM 20.2 GB, all B3 and project ports free, no python or llama process, last GPU use more than 30 minutes earlier.

### Live run (exactly once)

Command (project root, `PYTHONPATH=src`):
`.venv\Scripts\python.exe -m image_correction.b3_cluster_smoke --project-root . --settings .tmp/final-gpu-b6/b3-live.json --confirm-live --qualify-editor`

Exit code **3**; stdout `{"outcome": "failed", "reason": "probe_refused", "scratch_removed": true}`; wall 537.2 s (05:06:37 to 05:15:35 local). No retry. This is **a different failure from every earlier B3 attempt**: the credential and setup refusals are gone.

### Per-service outcome (from the report; all six children started)

| Service | correct key | TLS verified | plaintext refused | wrong key refused | idle lease | device observation | samples |
|---|---|---|---|---|---|---|---|
| vlm | true | true | true | true | passed | not_observed | 311 |
| sam3 | true | true | true | true | passed | observed | 311 |
| editor | true | true | true | true | passed | not_observed | 311 |
| embedding | true | true | true | true | passed | observed | 167 |
| knowledge | true | true | true | true | not_run | not_run | 0 |
| correction | true | true | true | true | not_run | not_run | 0 |

Correction now passes its keyed boundary check (earlier it was `correct_key` false, `owned_child_setup_refused`): the B3 correction-child fix is proven live. Jobs: `jobs: []` and `concurrent_submission: false` (the run failed before submitting any job). `host_lease_cross_check: not_available_read_only_api`. Qualification stages passed again: SDXL service concurrency and owned Images Edit qualification (files below).

### Failure class and diagnostics

Reason `probe_refused` is raised by the concurrent probe wave stage (sample probes of SAM and the editor alongside correction planning) or its siblings; the redacted report does not say which probe. Evidence that narrows it:

- The VLM log `runs/b3-20261005t220639-a75514dcc1a3ddf4/vlm.log` records `startup_phase_model_load` and **`descendant_startup_model_load_refused`**: the VLM gateway's owned llama backend refused its model load. The VLM and editor device observations are `not_observed`.
- On this single 8 GB GPU the launcher keeps VLM, SAM 3, editor and embedding services on GPU 0 together; a refused llama model load there is consistent with VRAM contention, but I did not verify that (no VRAM trace per service). So the likely class is: a single-GPU capacity limit of the six-service live topology, reasoned, not proven.
- The other five logs hold only `child_started` and `child_output_redacted`; there is no unredacted exception text (the earlier PM residual N5).

### Evidence (SHA-256)

| File | SHA-256 |
|---|---|
| `.tmp/b3l/reports/final-b3r-live-20261005T220556Z.json` (final report) | `c74f268ba895bedc0f90d0d4590dc96fc88a01e3d0fa7585182e46c166bdb184` |
| `runs/r2-final-b3r/20261005T220556Z/b3/service/sdxl-editor-service-concurrency.json` | `13c6d43479a56fbe3a69ef858c25d38cce638075fb7584b2ebcd817910b66ce1` |
| `runs/r2-final-b3r/20261005T220556Z/b3/http/images-edit-capability.json` | `33182db788d97ca9b382e38fd4469ed319e5b329af2e336f79999ec99cff341d` |
| `runs/r2-final-b3r/20261005T220556Z/b3/http/images-edit-qualification.json` | `cddb38b68aca9693ecf2a72d7b5d6d3bb78857f79d9e417d4809f349bc97c74a` |
| `runs/b3-20261005t220639-a75514dcc1a3ddf4/vlm.log` | `6647391c6dd6f9e54c9651faec2748fe2cfa994eb8cb5b78ad20a14705d6584f` |
| `runs/b3-20261005t220639-a75514dcc1a3ddf4/correction.log` | `2ca3ae93cf503205923f336d66044127b1480eb735ec99d4d1f50dc3c3beecef` |
| `.tmp/final-gpu-b6/b3-live.json` (settings) | `941647a3f374990972be61f02a48de97c79a6d8af92c7a1fab67448ef8f5c65f` |

### Teardown proof

The report lists every child as `reaped` and `tree_reaped` true: correction PID 26808, knowledge 35484, embedding 28196, editor 30520, sam3 8312, vlm 16596 (my launcher wrapper was PID 32872). After the run: none of those PIDs is alive, no python, llama-server or editor_worker process, ports 8070, 8080, 8090, 8100, 18070, 18080, 18090, 18092, 18093, 18100 and 18443 free, VRAM 0 MiB, report `gpu_returned: passed`, `ports_free: true`, `scratch_removed: true` (741,993,271 bytes reclaimed). The launcher keeps its empty `runs/b3-*` tree by design.

### Configuration audit

No tracked value changed. Ignored local files only: `.tmp/final-gpu-b6/b3-live.json` and `b3-dry.json` (paths, report path and `jobs` are configurable; `poll_milliseconds` 100 within 50..5000), two envelope files (test-only inputs derived from a stored request).

### not_run

B3 per-service device observation for VLM and editor, knowledge and correction idle lease and device observation, the jobs stage (no job submitted), concurrent submission, the lease cross-check. Independent diagnosis of the VLM model-load refusal (no VRAM trace taken) and any retry (single run allowed).

### Four labels

- **Current status:** BLOCKED for B3 (live run failed at the probe stage); the credential, setup and correction-boundary defects are fixed.
- **What was already done:** all six services start with correct keys and pass the boundary checks; SDXL concurrency and Images Edit qualification pass; the report and logs are retained.
- **What the next agent must do:** decide whether B3 can pass on a single 8 GB GPU at all (likely needs a smaller concurrent footprint, such as a VLM with fewer layers on GPU, or the H200 profile), and whether to add an unredacted setup or probe reason (residual N5). Any rerun needs a fresh report path and a stated cause first.
- **What must not be repeated:** do not rerun B3 on the same single-GPU topology without a capacity change; do not reuse report `final-b3r-live-20261005T220556Z.json`; the earlier credential and correction-setup fixes need no further proof.

### Lessons

- A redacted `probe_refused` hides which probe failed. Preventive rule: record a per-probe sub-reason in the report so a single live run is diagnosable without a retry.

## Part 4: B3 best-effort single-GPU live run (2026-10-06, Claude Code, `sonnet-implementer-medium`)

Base: HEAD `8d5c824` (docs-only on top of merge `72dcfbe`); `git diff 72dcfbe HEAD -- src scripts configs` is empty, so the PM's evidence checks at `72dcfbe` apply. No tracked file edited apart from this append, no commit, no `.secrets/` access, no network beyond loopback. Interpreter: project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=src`, project-local TEMP/TMP.

### Outcome

**The one authorized live run FAILED before any service started, and the failure is operator error in my settings, not a product defect.** Exit 3; stdout `{"outcome": "failed", "reason": "unexpected_exception", "services": []}`; wall 49.0 s. No child, port or GPU model was ever started (board 0 MiB before, during and after). The lease-sharing, ownership and TLS boundaries this run was meant to prove were **not exercised**. The live run is spent per the brief; I did not retry.

### Preconditions

- Evidence scripts: the PM's results at `72dcfbe` stand (failures 0). I re-ran `verify_evidence_bindings.py` on the four tracked single-GPU profiles (`vlm`, `sam3`, `editor-sdxl`, `embedding` `-b3-single-gpu.example.yaml`): failures 0 each. This is where I went wrong, see the cause below: hash agreement does not prove the evidence is current for the implementation.
- Host: VRAM 0 MiB, free RAM 19.8 GB (>= 17.5), no project python, llama-server or editor process, B3 ports free. Foreign `codex` processes left alone.
- Inputs: two `correction-job-v1` envelopes rebuilt from the Part 3 envelopes (unique idempotency keys `b3be-seed-{0,1}`, job output under `runs/r2-final-b3be/<stamp>/job-output`), validated through `CorrectionJobSubmissionEnvelope`.
- Settings `.tmp/b3-best-effort/b3-live.json` (SHA-256 `2286029f083ee22cc299c995f974874c25b1b515b44dc37ba88f6f786c84a317`): the tracked `scripts/b3-launcher.single-gpu.example.json` with only `jobs`, `qualification` (the Part 3 block, `poll_milliseconds` 100) and `report_path` filled; `lease_budget_policy: best_effort` and every timeout and lease value unchanged; `profile_paths` stayed on the tracked single-GPU examples.
- The dry run needs the explicit `--dry-run` flag; without it the command refuses with `live_confirmation_required` (exit 3, no side effects). With the flag: `dry_run_validated`, `lease_budget: not_guaranteed`, `uncovered_pair_count: 12`.

### Live run (exactly once)

`.venv\Scripts\python.exe -s -m image_correction.b3_cluster_smoke --project-root . --settings .tmp/b3-best-effort/b3-live.json --confirm-live --qualify-editor`

Report fields: `lease_budget: not_guaranteed`, `lease_budget_policy: best_effort`, `gpu_returned: passed`, `ports_free: true`, `cleanup_completed: true`, `scratch_removed: true` (49,621 bytes), `children: []`, `jobs: []`, `lease_timeout_services: []`, all six service rows `not_run` (`correct_key` false, `samples` 0). The only probe record is `...-qualification` (service `editor`), outcome `refused`, reason `unexpected_failure`; its per-service VRAM before and after are `observed` at 0 MiB for vlm, sam3, editor and embedding.

### Failure class and cause

- **Class:** setup-stage defect in my settings. The launcher runs the keyed editor qualification before it starts children, and that stage raised. The launcher maps the exception to the generic `unexpected_failure` and `unexpected_exception` (no typed reason, no exception text persisted: residual N5 again).
- **Cause (proven by CPU reproduction of the same call, not observed in the live log):** `configs/services/editor-sdxl-b3-single-gpu.example.yaml` binds **placeholder** SDXL base evidence (`runs/r2-wp5-sdxl-requal/qualification/sdxl-editor-qualification.json`; its own comment says so). `run_sdxl_editor_service_concurrency_smoke` loads that base report through `load_sdxl_editor_capabilities` first. Running exactly that call on CPU against the tracked example raises `EditorLiveSmokeError: SDXL capability evidence is stale for this implementation`. The same call against the Part 3 binding (`runs/r2-final/20261003-191432/sdxl-base/...`) is accepted. The hashes in the example match the files, so `verify_evidence_bindings.py` passes while the evidence is stale for the code identity. That the live exception was this exact one is **reasoned** (stage, timing and the empty service output directory all match; the live exception text is not persisted).
- The brief anticipated this ("if the tracked single-GPU example profiles need local evidence paths, make ignored local copies the way Part 3 did"). I verified bindings but not currency, then ran live. This is my miss, not a gap in the PM's instructions.

### Prepared for a rerun (nothing run; the PM must authorize)

- `configs/evaluation/b3-be-editor-sdxl.local.yaml` (ignored, SHA-256 `01258e1adbef25dadebd110632ffd8ebcae55e15e023c572d98f76593f37fb33`): the tracked single-GPU editor profile with only the evidence bindings (two sections) replaced by the Part 3 first-run SDXL base and service bindings. Bindings verify (failures 0); the capability load accepts it on CPU.
- `.tmp/b3-best-effort/b3-live2.json` (SHA-256 `215f4ff247121c556cf5641f353c31e7ade2487cb331314ff9755da3909e08ba`) and `b3-dry2.json`: as above with `profile_paths.editor` pointing at that local copy and fresh output roots `runs/r2-final-b3be/20261006T094054Z/b3/{http,service}`, report `.tmp/b3-best-effort/reports/b3be-live2-20261006T094054Z.json`. `--dry-run` on `b3-dry2.json` validated (exit 0). If the PM authorizes a rerun, the live command is the one above with `b3-live2.json`.
- Other stale bindings were not checked beyond binding verification: the SAM 3 and embedding single-GPU profiles bind `null` evidence; the VLM profile binds its own reasoning evidence (verified). A rerun may expose further stage failures.

### Evidence (SHA-256)

| File | SHA-256 |
|---|---|
| `.tmp/b3-best-effort/reports/b3be-live-20261006T093724Z.json` (live report) | `7c2429fd04682cbddeacc56de453be0ea5627bda08649b66364fd5a362fbb3ac` |
| `.tmp/b3-best-effort/reports/b3be-dry-20261006T093724Z.json` (dry report; note the first dry attempt without `--dry-run` was overwritten by the valid dry run) | `313cc610ccb93d68c7e3ea367c03295c39ad6be1cf8b02aaa50dd7536ae1003a` |
| `.tmp/b3-best-effort/b3-live.json` (settings, spent) | `2286029f083ee22cc299c995f974874c25b1b515b44dc37ba88f6f786c84a317` |

No child logs exist (the empty `runs/b3-20261006t093806-a6337beb916d2b52` tree holds no files); stderr was empty and stdout held only the one-line summary.

### Teardown proof

No child was started. After the run: no python, llama-server or editor process (only foreign `codex`), ports 8070, 8080, 8090, 8100, 18070, 18080, 18090, 18092, 18093, 18100 and 18443 free, VRAM 0 MiB, report `gpu_returned: passed`. Scratch reclaimed by the launcher: 49,621 bytes; my own TEMP tree was empty and was removed. Kept for the PM's rerun decision: the reports above, `b3-live.json`, `b3-live2.json`, `b3-dry2.json` (and its report), `inputs/` envelopes and three small helper scripts under `.tmp/b3-best-effort/`.

### Configuration audit (ignored local copies only)

No tracked value changed. Local files: `.tmp/b3-best-effort/b3-{live,dry,live2,dry2}.json` (paths, report path, `jobs` and `qualification` are configurable; `poll_milliseconds` 100 within 50..5000; `lease_budget_policy` and all timeouts copied unchanged from the tracked example), `configs/evaluation/b3-be-editor-sdxl.local.yaml` (artifact-bound evidence paths and hashes only), two envelope files (test-only).

### not_run

The whole B3 cluster stage set: service starts, boundary checks, idle lease, probe wave, jobs, concurrent submission, lease cross-check, lease waits and holds, and the expected `lease_wait_timed_out` observation. The Images Edit qualification and SDXL service concurrency stages also did not run (they come after the failing capability load). Retry (budget spent).

### Four labels

- **Current status:** BLOCKED for a PM decision. The run is spent and produced no B3 evidence; the cause is a stale-evidence setup error, now corrected locally.
- **What was already done:** both settings dry-run validated; the cause was reproduced on CPU; a corrected ignored local editor profile and settings are ready; GPU, ports and processes are clean.
- **What the next agent must do:** if the PM authorizes one more live run, re-check GPU idle and free RAM, re-run `--dry-run` on `.tmp/b3-best-effort/b3-dry2.json`, then run `--confirm-live --qualify-editor` on `b3-live2.json`. The PM may consider a typed reason or a currency check so a stale binding is refused in the dry run.
- **What must not be repeated:** do not rerun `b3-live.json` or reuse report `b3be-live-20261006T093724Z.json`. Do not treat `verify_evidence_bindings.py` alone as proof that a profile's evidence is current for the code. Do not go live unless `load_sdxl_editor_capabilities` passes on CPU for the exact editor profile.

### Lessons

- Symptom: a live run died at the qualification stage in 49 s with only `unexpected_exception`. Root cause: placeholder evidence bindings in a tracked example profile match their file hashes but are stale for the implementation, so a hash-binding verifier is green while the launcher rejects the evidence. Prevention rule: before any live B3 run, execute the CPU `load_sdxl_editor_capabilities` check (or a dry run extended with it) on the exact editor profile, and use the local copy that binds the current qualified evidence. A binding check is not a currency check.

## Part 4b: B3 best-effort single-GPU live run, second and final run (2026-10-06, Claude Code, `sonnet-implementer-medium`)

Authorized by the PM message "exactly ONE more live run" (decision pending user review). Same base as Part 4 (`git diff --quiet HEAD -- src scripts configs` exit 0 before the run). No tracked file edited apart from this append, no commit, no `.secrets/` access, loopback only.

### Preconditions (rechecked)

VRAM 0 MiB; free RAM 19.9 GB; no project python, llama-server or editor process; B3 ports free; `verify_evidence_bindings.py` on `configs/evaluation/b3-be-editor-sdxl.local.yaml` failures 0. The first dry run of `b3-dry2.json` returned `setup_refused` (exit 2) only because the create-only report path `b3be-dry2-20261006T094054Z.json` already existed from my earlier dry run; I deleted that old dry report (no setting changed) and the dry run validated (`dry_run_validated`, `not_guaranteed`, 12 uncovered pairs).

### Live run (exactly once)

`.venv\Scripts\python.exe -s -m image_correction.b3_cluster_smoke --project-root . --settings .tmp/b3-best-effort/b3-live2.json --confirm-live --qualify-editor`

Exit **3**, stdout `{"outcome": "failed", "reason": "boundary_refused", ...}`, wall 592.5 s (16:43:54 start), stderr empty. No retry. **This is B3 evidence: all six services started and the launcher got through qualification, boundary checks and the job-probe stage.** The expected outcome was `incomplete` with `lease_wait_timed_out`; the top-level result is instead `failed`/`boundary_refused`, although the `lease_wait_timed_out` observation was recorded at probe level.

### Per-service outcome (report)

| Service | GPU | correct key | TLS verified | plaintext refused | wrong key refused | idle lease | device observation | samples | lease timeouts before to after |
|---|---|---|---|---|---|---|---|---|---|
| vlm | 0 | true | true | true | true | passed | **not_observed** | 338 | 0 to **1** |
| sam3 | 0 | true | true | true | true | passed | observed | 338 | 0 to not read |
| editor | 0 | true | true | true | true | passed | not_observed | 337 | 0 to 0 |
| embedding | 0 | true | true | true | true | passed | observed | 141 | 0 to 0 |
| knowledge | none | true | true | true | true | not_run | not_run | 0 | n/a |
| correction | none | true | true | true | true | not_run | not_run | 0 | n/a |

`lease_timeout_services: ["vlm"]`; `jobs: []`; `concurrent_submission: false`; `host_lease_cross_check: not_available_read_only_api`. The report holds lease **timeout counters only**, not wait or hold durations, so measured waits and holds are `not_run` (not recorded by the launcher).

### Probe records (report)

| Probe | Service | Outcome | Reason | Lease timeouts attributed | Board VRAM before to after (MiB, GPU 0) |
|---|---|---|---|---|---|
| qualification (SDXL concurrency + Images Edit) | editor | passed | none | none | 0 to 0 (services not yet up) |
| embedding | embedding | passed | none | none | 0 to 152 |
| sam3-0 | sam3 | passed | none | none | 152 to 0 |
| editor-0 | editor | **refused** | `service_http_refused` | none (editor counter 0) | 152 to 0 |
| job-0 | correction | **incomplete** | `lease_wait_timed_out` | `vlm` | 152 to 1896 |
| job-1 | correction | aborted | `cancelled` | `vlm` | 152 to 1896 |

The qualification stage passed this time: the stale-evidence cause from Part 4 is confirmed (same launcher, same example profile, only the four evidence bindings replaced). Retained qualification evidence is below. The board peak seen in the snapshots is 1896 MiB; the report has no continuous peak or RSS trace.

### Failure class and causes

1. **VLM lease timeout (proven).** `runs/b3-20261006t094356-66001cc3e932176a/vlm.log` records `startup_phase_model_load`, `descendant_startup_model_load_refused`, `descendant_reason_gpu_lease_timeout`; the VLM lease-timeout counter rose 0 to 1; the probes list `vlm` in `lease_timeout_services` and `sharing_services` `sam3, editor, embedding` for the job probes. So on one GPU the VLM's model load was refused because it did not obtain the host GPU lease within its configured 30 s wait while the other services held GPU 0. This is exactly the best-effort sharing behaviour; it is not a lease-ownership, TLS or teardown defect.
2. **Top-level `boundary_refused` instead of `incomplete` (reasoned).** The VLM never reached a loaded state (`device_observation: not_observed`, jobs list empty), so the launcher's boundary stage refused the cluster; the report does not persist which check raised it. I did not read the launcher branch that picks `boundary_refused` over `incomplete`; treat the mapping as reasoned.
3. **editor-0 probe `service_http_refused` (unresolved).** The probe's per-probe sub-reason says the editor service refused the HTTP request; the editor's own lease-timeout counter stayed 0 and no editor events were recorded. Its cause is not determinable from the redacted logs (all five non-VLM logs hold only `child_started` and `child_output_redacted`). Reasoned guess only: the editor probe overlapped the VLM startup failure window, since the VLM lease-timeout event appears in the editor-0 record, but I have no evidence of causation.

### Evidence (SHA-256)

| File | SHA-256 |
|---|---|
| `.tmp/b3-best-effort/reports/b3be-live2-20261006T094054Z.json` (live report) | `c6fcd7adb450f9a46f0c44636428074329271c416ee696e8ff060e64027a7b1a` |
| `.tmp/b3-best-effort/reports/b3be-dry2-20261006T094054Z.json` (valid dry report) | `5576a4a62eb883e90246166616d0d4dcd3c0ff46933339f59cd012b17bcaece4` |
| `.tmp/b3-best-effort/b3-live2.json` (settings, spent; deleted afterwards) | `215f4ff247121c556cf5641f353c31e7ade2487cb331314ff9755da3909e08ba` |
| `configs/evaluation/b3-be-editor-sdxl.local.yaml` (ignored local profile, kept) | `01258e1adbef25dadebd110632ffd8ebcae55e15e023c572d98f76593f37fb33` |
| `runs/b3-20261006t094356-66001cc3e932176a/vlm.log` | `22bcc5e39ffc41188a17d5f002ae1793a191c2dd254fd7824c81ffb6d8d35225` |
| `.../correction.log`, `editor.log`, `embedding.log`, `knowledge.log`, `sam3.log` (identical content) | `2ca3ae93cf503205923f336d66044127b1480eb735ec99d4d1f50dc3c3beecef` |
| `runs/r2-final-b3be/20261006T094054Z/b3/service/sdxl-editor-service-concurrency.json` | `886a140da938cc94850bfa4407475eace7fda199d1033e65fe7ee600c21a8b1a` |
| `runs/r2-final-b3be/20261006T094054Z/b3/http/images-edit-capability.json` | `69dfa4ca7efdebaf09adbc794feefe9261e1df42ff94c39f7177578f56e20a24` |
| `runs/r2-final-b3be/20261006T094054Z/b3/http/images-edit-qualification.json` | `8121258f30e21bebd84fcd98224f3edcf2c1f7ad3265efc72e5fe62ecb8559ac` |

Run trees `runs/b3-20261006t094356-66001cc3e932176a` (logs, two job request blobs, planning evidence for job-0) and `runs/r2-final-b3be/20261006T094054Z` (about 15.3 MB of qualification images) are retained as evidence. The empty first-run tree `runs/b3-20261006t093806-a6337beb916d2b52` and `runs/r2-final-b3be/20261006T093724Z` hold no files.

### Teardown proof

The report lists all six children `reaped` and `tree_reaped` true: correction PID 27832, knowledge 14012, embedding 12268, editor 24396, sam3 25456, vlm 41444. After the run: no B3 port is listening (only `TimeWait` entries on 18070, 18080 and 18092 from closed sockets), VRAM 0 MiB, report `gpu_returned: passed`, `ports_free: true`, `cleanup_completed: true`, `scratch_removed: true` (732,928,948 bytes reclaimed by the launcher). Six python processes seen later (PIDs 35252, 20764, 31636, 4584, 34096, 33156, a `pytest tests/unit/test_wp8_report.py` tree) started at 16:54:30, after my run finished, and belong to another session; none is mine and I did not touch them. No llama-server or editor process.

### Configuration audit (ignored local copies only)

No tracked value changed. `b3-live2.json`: copy of the tracked single-GPU example with `profile_paths.editor` to the ignored local profile, fresh `qualification` output roots and `report_path` (all configurable); `lease_budget_policy: best_effort` and every timeout and lease value unchanged. The local editor profile changes only artifact-bound evidence paths and hashes. Envelopes are test-only inputs.

### not_run

Jobs stage (no job completed), concurrent submission, measured lease waits and holds (not recorded), host lease cross-check, knowledge and correction idle lease and device observation, VLM device observation, a continuous VRAM and RSS trace, any retry (budget spent).

### Residual for R3 (PM request)

**The dry run does not check evidence currency.** A stale evidence binding (hash matches, evidence stale for the implementation) passes `verify_evidence_bindings.py` and the `--dry-run`, and is refused only at live time inside the keyed qualification, with an untyped `unexpected_failure` and top-level `unexpected_exception` and no persisted exception text (Part 4, first run). Suggested R3 fix: run `load_sdxl_editor_capabilities` (and the equivalent currency checks) during the dry run on the editor overlay, and map `EditorLiveSmokeError` to a typed reason such as `editor_evidence_stale`. Also note the create-only dry-run report path refuses a second dry run with a generic `setup_refused`.

### Four labels

- **Current status:** TESTING complete for this run; B3 best-effort evidence obtained, result `failed`/`boundary_refused` with a proven VLM lease timeout. A PM decision is needed on how to classify it.
- **What was already done:** both live runs spent; qualification, six-service keyed boundaries (key, TLS, plaintext and wrong-key refusal) and idle lease for the four GPU services passed on one 8 GB GPU; a VLM lease timeout was observed through counter, probe attribution and log; teardown clean.
- **What the next agent must do:** decide whether `failed`/`boundary_refused` with an observed lease timeout meets decision 150 (it proves lease sharing and a lease-timeout path but not timeout freedom or a completed job); decide whether to raise the VLM wait (`service_lease_timeout_seconds.vlm`, 30 s) or lower the co-resident set before any further live work; file the R3 residuals (typed boundary reason, per-probe causes for editor-0, wait and hold durations, currency check in the dry run).
- **What must not be repeated:** do not rerun `b3-live2.json` or reuse report `b3be-live2-20261006T094054Z.json`; do not repeat qualification (it passed); no further live run without a stated capacity or timeout change and PM authorization.

### Lessons

- A create-only report path makes a repeated dry run fail with the generic `setup_refused`. Preventive rule: give each dry-run attempt a fresh report path, and do not read `setup_refused` as a settings error before checking the report file.
