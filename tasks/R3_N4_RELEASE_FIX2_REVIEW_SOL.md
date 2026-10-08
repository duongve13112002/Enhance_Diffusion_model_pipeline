# R3-N4 release fix 2: delta re-review, round 2

**VERDICT: FAIL.** The ordinary committed-file checks, warm-up allocator checks, predecessor gate and cross-scope interrupt fixes pass the permitted CPU checks. The new launch boundary still executes unverified worktree code before checking it. A persistent worktree startup hook changes the real mask decoder while both seal/run preflights accept the reviewed map and claim a clean tree (F1). The printed logging command also overwrites existing process-exit evidence on a refused duplicate invocation (F2).

- Date: 2026-10-08. Fresh reviewer; requested assignment: GPT-6.1 Sol, high effort. This session does not expose an independent model/effort-setting verifier. The implementer's context was not used; the two round-1 reports and fix-2 handoff were read. The parallel round-2 Claude review was not read or coordinated.
- Commit: `6bda5a30d40e1b23973ba7767a643e6e7376d044`; delta `e368bb86f1fa1b011f4792b5c3ee4854fcf51a4c..6bda5a30d40e1b23973ba7767a643e6e7376d044`; branch `r3-bounded-drift-20261006`.
- Scope: the eleven changed files and their immediate callers/configuration. Removing the five PM-owned live-file edits is intended and is not a finding. No unchanged-code P0/P1 review miss was found. No tracked file, index, commit or remote was changed by this review; only this new review file and reviewer-owned ignored scratch/evidence were written.
- Configuration impact of review: **None**: no runtime, profile, dependency, deployment or resource setting is changed. The candidate's changed-value audit is checked below.
- Evidence directory: [review-n4fix2-evidence](../.tmp/review-n4fix2-evidence/). It holds the bounded test log, probe source/results and PowerShell double results. It contains no model, credential or historical calibration artifact. Neither the separate running GPU worktree nor existing calibration outputs were read, changed or deleted.

## Per-item disposition

| PM merged item | Disposition | Evidence and limit |
|---|---|---|
| 1. Warm-up before device-free baseline; strict checks and post-exit gate | **Fixed in CPU/source scope; GPU acceptance not_run** | `n4_preservation.py:586-650`, `:677-678`; `n4_gpu.py:220-223`, `:273-285`; PM script `:59-73`. No artifact/model is loaded in the warm-up. Allocated/reserved must be zero both before and after. All variants/dtypes, separate library residency, and one-byte allocator/device residue tests pass. No later model-owned allocation is incorporated into the wrapper baseline. Small synthetic shapes may miss later lazy residency, which still refuses rather than moving the baseline. |
| 2. Complete binding before first project import; identity in success/failure evidence | **Not fixed: F1, P1** | Real 264-file binding rejects persistent mask-file mutation, wrong commit/map and ordinary untracked files. However startup code and the verifier itself execute before verification. A persistent `src/sitecustomize.py` makes both original entrypoint preflights accept unchanged reviewed hashes while the real decoder selects 15 instead of 1 pixel. Normal success/failure reporting improvements do not repair this authority boundary. |
| 3. Canonical predecessor bytes; correct reviewed implementation commit | **Fixed, conditional on trusted launch** | `n4_binding.py:128-156`; `n4_gpu.py:71-73`, `:97-111`, `:188-190`; `n4_pilot.py:459-463`. Missing, whitespace-mutated and wrong-identity predecessor cases refuse before artifact work. The supplied implementation commit is checked against HEAD and recorded separately from archival `base_commit`. Protected historical report bytes were not independently reopened in this review. |
| 4. First-interrupt precedence across nested owners | **Fixed for the original probes** | `cleanup_step`/`finish_errors`, constructor, close, pilot and wrapper changes. Tracked constructor/pilot/move/peak cases pass. Added simultaneous model-move interrupt, thread error, sync interrupt and measurement interrupt preserve the exact first object and attempt later owners. Warm-up operation interrupt plus workspace error also preserves the exact first object and failed evidence. |
| 5. Child PowerShell isolation; no `$PROFILE` clobber; checkout-independent hashes | **Core fixes verified; F2 and R1 remain** | Child parameter overrides, caller cwd/environment/profile isolation and LASTEXITCODE cases pass. Real LF/CRLF snapshots produce the identical 264-file map/state. Script retains failed setup worktrees (R1); the surrounding Tee command can overwrite an earlier output log (F2). Original source PS1 is also outside the pre-execution trust boundary discussed in F1. |

## Findings

### F1 — P1: executable admission uses already-executed, unverified code

- **Class:** evidence/implementation identity and startup trust. **Delta defect**, continuing the merged complete-code-binding finding; not an unchanged-code review miss.
- **Locations:** `scripts/n4_gpu_comparison.py:3-11`; `src/image_correction/n4_binding.py:68-75`, `:159-184`; `scripts/n4_gpu_release_fix2.ps1:38-40`, `:50`, `:54`, `:57`. The PM source script is executed by the task command at `tasks/R3_BOUNDED_DRIFT_TASK.md:2325`, before its bytes are independently checked.
- **Root cause:** `-B` and `PYTHONNOUSERSITE=1` do not disable Python's environment-site `.pth` processing or `sitecustomize`. The configured worktree `src` is on startup `sys.path`. The entrypoint then imports stdlib names and executes `n4_binding.py` through `runpy.run_path` before comparing any checkout bytes. All later checks run inside that already-executed interpreter. Including these files in a later hash map cannot establish which earlier bytes or loaded functions executed.
- **Steps / exact probe:** `probes.py` builds a `git archive` snapshot of committed src/scripts/configs under the review scratch, with a scratch-only Git index (`git read-tree`), actual read-only object database and real Git executable. It asserts copied-package origin in every relevant child. First, the unmodified binding yields 264 files and state `323cdc660e67a7a2c4fde2bab7d75c70aeaea49bb29096757818766f62f3f380`. A normal persistent validator inversion changes 1 selected pixel to 15 and is rejected. Then add a persistent `src/sitecustomize.py` before launching canonical Python with the PM's `-B`, PYTHONNOUSERSITE, PYTHONDONTWRITEBYTECODE and src PYTHONPATH settings.
- **Attack behavior:** the hook imports the actual copied project, wraps the actual calibration mask validator to invert the synthetic 4x4 PNG, and intercepts only `subprocess.run` calls for Git `status`/`ls-files` to hide the untracked startup addition. HEAD, object lookup, committed blob comparisons and the original `preimport`/`execution_binding` logic are unchanged. It replaces `n4_gpu.main` with a CPU observation function so no GPU or model is invoked. This represents code that can be changed before the entrypoint imports that function, not a successful real GPU report.
- **Observed:** both the original **seal** and **run** entrypoint preflights complete and dispatch the changed main. The run branch also verifies an expected-map freeze. Each observation reports `clean_tree=true`, exactly the original reviewed code-state hash, project import **before** preflight, and **15** selected pixels. `probe-results.json` and `startup-run-result.json` record the results. The package/source file bytes themselves remain the reviewed blobs; the executing decoder function differs. **Reproduced.** No transient swap, file deletion by the hook, installed-site modification, hostile Git installation or GPU call is required.
- **Second reproduction:** append a marker write to the copied `n4_binding.py` before its function definitions and launch the exact entrypoint. It eventually exits 1 for a dirty tree, but `bootstrap-marker.txt` has already been written by the unverified verifier. Thus even a refusal cannot uphold the claimed before-execution boundary. The bootstrap edit is removed in scratch after the probe.
- **Expected:** changed startup, script or verifier bytes must be refused before any worktree project code or unauthorized side effect executes; only verified code may establish/report GPU execution identity.
- **Why it matters:** an accepted binding can authorize changed mask interpretation or changed run/report behavior. The hook has arbitrary execution authority before every subsequent check, including predecessor checks. The current clean detached worktree may be honest; this is a defect in enforcing the promised persistent-mutation boundary.
- **Sibling sweep:** ordinary source/mask edits and ignored/untracked additions are rejected when the interpreter is uncompromised; wrong HEAD/map and CRLF cases are covered. Writable script-directory stdlib shadowing and changes to the PS1/Python entrypoint/bootstrap share the same reasoned pre-verification hole. Installed Python `site.py:206,629-635` confirms `.pth` execution and startup customization. The canonical venv currently has `a1_coverage.pth`, `distutils-precedence.pth` and an editable-source `.pth`; these were inspected read-only, not modified. Ordinary `.pth` files placed in PYTHONPATH `src` are **not** automatically treated as site directories; the reproduced worktree hook is `sitecustomize.py`. Hostile installed dependencies and concurrent checkout mutation remain outside the stated contract and are not used to justify this finding.
- **Minimal fix:** establish an independent trusted launch boundary. Verify the PS1, Python entrypoint and stdlib-only verifier against the fixed reviewed commit before executing their checkout bytes. Launch Python without environment/startup customization and writable cwd/script-dir import precedence (for example, an isolated `-I -S` trusted launcher), then add only explicitly approved dependency/source roots without executing worktree `.pth`/startup hooks. Verify the complete allowed checkout before importing its package, and keep the existing entry/exit checks and failure identity. Add the persistent startup-hook and modified-bootstrap probes as regressions. Merely adding `sitecustomize.py` to a later map does not fix code that has already run.

### F2 — P2: refused duplicate command destroys prior process-exit evidence

- **Class:** create-only evidence publication / data loss. **Delta command defect** at `tasks/R3_BOUNDED_DRIFT_TASK.md:2325`; related preservation claim at `:2322`.
- **Steps:** in reviewer scratch, create a dummy PM output log containing `ORIGINAL PROCESS-EXIT EVIDENCE`. Invoke a child `powershell.exe -NoProfile -File` which prints the same existing-worktree refusal and exits 1, through the exact documented `2>&1 | Tee-Object -FilePath <log>` construction. No actual run worktree, GPU or historical log is used.
- **Observed vs expected:** the child exits 1 and the log contains only `New GPU worktree must not already exist`; the original marker is gone. `pm-summary.json` records `old_log_overwritten=true`. **Reproduced.** A second invocation of the printed real command would hit script line 25 and overwrite the fixed-path first-run log in the same way. Expected: refuse an existing evidence destination without changing it, before starting the child.
- **Scope / precondition:** the prose says the output path must be unused, but the command does not validate or atomically enforce that condition. JSON freezes/reports and attempts are create-only; this finding concerns the sole persisted PM post-exit output, which the new script does not otherwise store. It is not a claim that any current PM evidence was overwritten.
- **Minimal fix:** open the log with exclusive/create-new semantics in the trusted parent wrapper before launching the child and stream output into that owned handle; preserve the child's nonzero exit code. A new unique path plus an enforced create-only guard is also acceptable. A non-atomic existence check alone leaves a clobber race.

### R1 — P3, non-blocking: setup failure retains a worktree with no run evidence

- **Class:** temporary owner lifecycle. New script locations `scripts/n4_gpu_release_fix2.ps1:25-55`; no cleanup/finally path exists.
- **Steps / result:** `pm_failure_probe.ps1` invokes the **unchanged candidate script** in a child, replacing only Git with a labelled owner double that creates a scratch directory. Missing CPU-freeze copy fails at line 35; a second case with both dummy inputs fails because its dummy project lacks Python at line 50. Both leave the new directory behind; there is no worktree removal call. **Reproduced with an owner double; real Git registration retention is reasoned from the same path.** No real Git worktree was created in these probes.
- **Expected / minimal fix:** preflight required interpreter/source data before acquiring the worktree. On setup failure before immutable run evidence exists, clean up the owned checkout/registration; after a sealed/attempted run, explicitly preserve evidence and hand its cleanup to PM. This residual does not imply deleting any existing GPU worktree or evidence. All exercised children exited; no GPU/service process was started.

## Coverage and commands

| Dimension | Coverage / outcome |
|---|---|
| Original inverted-mask attack | Real committed snapshot changes actual decoder 1 -> 15; uncompromised binding refuses. Startup variant bypasses both preflights: F1. |
| Complete map / mismatches | 264 package/script/config files; direct byte and HEAD/map comparison, clean/untracked/ignored guards, link/reparse refusal inspected. Tracked attacks pass; verification authority fails F1. |
| Startup / scripts / installed `.pth` | Source and Python startup flow inspected; persistent worktree startup bypass and modified bootstrap side effect reproduced. No installed environment changed. |
| Warm-up / baseline | Both dtypes/all architectures; zero allocator pre/post; fixed independent library residency; one-byte allocator/device leak rejection. Wrapper baseline remains before all model loads; second LocalMetrics warm-up does not replace it. Live lazy dispatch not inferred. |
| Nested lifecycle / interrupts | Original close/constructor/pilot/peak probes now tracked and pass; additional simultaneous owner faults preserve first exact interrupt and continue cleanup. Error evidence retains primary diagnostics separately. |
| Evidence / predecessors | Fixed canonical path/digest, CPU freeze/device and failed-release identity gates tested with labelled inputs; correct reviewed HEAD and archival base are separate. Create-only JSON/attempts preserved. Log clobber is F2. |
| PowerShell cwd/env/profile | Child header override and full-script setup-failure doubles; caller location/PYTHONPATH/PROFILE unchanged. Child state changes are contained by process exit. No `$profile` assignment remains. |
| PowerShell LASTEXITCODE | Exact run/post-exit segment with CPU command doubles: run 3/query 0 still refuses; run 0/query 7 refuses; nonzero/N/A process memory refuses; empty output/zero exits passes the segment. `$runExit` is captured before query overwrites LASTEXITCODE. No live physical-release claim. |
| Processes / worktrees | Candidate calls are synchronous, no background launch added. All reviewer children completed; no real worktree registration or GPU process started. Setup worktree retention is R1. Live cancellation, native query hangs and external runner teardown not_run. |
| LF/CRLF | Actual real-Git committed snapshot under both materializations yields identical entire map/state; profile override/CRLF tests pass. CPU archived bytes are not normalized. |
| CPU behavior / regressions | All allowed N4 and evidence-scope tests pass, including archival CPU paths and required settings/geometry/failure tests. No new model/metric/permission/profile behavior found. |
| Docs / configuration / scope | N063 and task audit checked against changed code. First-project-import/complete-enforcement claim is false (F1). PM-owned file removals are intentional. No ruff/mypy/full-suite replay. |
| Secrets / other tasks | No credential directory, live GPU worktree or calibration output touched; no network/download/provider/install/model/GPU action. |

Actual bounded pytest command, after a file-based launcher asserts source origin, disabled user site and canonical interpreter/pip metadata:

```powershell
$wt = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift'
$py = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = "$wt/src"
$env:TEMP = "$wt/.tmp/review-n4fix2/temp"
$env:TMP = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = "$wt/.tmp/review-n4fix2/hypothesis"
& $py -B "$wt/.tmp/review-n4fix2/run_tests.py" "$wt/src" -o "pythonpath=$wt/src" -n 2 --basetemp="$wt/.tmp/review-n4fix2/pytest" -p no:cacheprovider tests/unit/test_n4_preservation.py tests/unit/test_evidence_hash_scopes.py
$env:CUDA_VISIBLE_DEVICES = '-1'
& $py -B "$wt/.tmp/review-n4fix2/probes.py"
& $py -B "$wt/.tmp/review-n4fix2/startup_run_probe.py"
powershell.exe -NoProfile -File "$wt/.tmp/review-n4fix2/pm_probes.ps1"
powershell.exe -NoProfile -File "$wt/.tmp/review-n4fix2/exitcode_probe.ps1"
```

- **Result:** 276 passed in 80.88 seconds, Windows, Python 3.12.10/pip 25.0.1. `tests.log` retains output. One initial native `-c` launcher lost literal quotes before pytest collection; the file launcher corrected it. Initial snapshot-index/stat setup refused before probes; a fresh scratch-only `git read-tree` index corrected the harness. These are disclosed setup failures, not test kills or product findings.
- **Mutation budget:** two copied-source attack edits (mask inversion; bootstrap marker) and one persistent startup addition; at most three attack mutations, only reviewer scratch. Direct mask mutation is detected; bootstrap side effect and startup bypass violate the boundary. No additional regression mutants or old mutant replay. Original cross-scope probes that are now tracked were covered by the single permitted suite, not redundantly rerun as standalone tests. Extra combinations and the startup/PowerShell probes address new coverage.
- **Offline evidence:** actual Python startup source and canonical `.pth` declarations inspected; warm-up interfaces and limits cross-checked with N063 and changed source. No fresh upstream/library compatibility claim, active CUDA initialization, inference or benchmark.

## Configuration audit, row by row

These correspond to all 17 operational rows in the fix-2 task audit. Named tests below are in the authorized module and passed. No new service, provider, network endpoint, worker topology, RAM/VRAM budget, retry, model-selection or metric-quality setting is added by this delta.

| Changed value / source | Validation | Example/profile | Override/failure evidence | Literal class / review |
|---|---|---|---|---|
| `N4PilotSettings.dtype` warm-up | float16/float32 explicit | Four GPU profiles | `fix2_warmup_separates_library_handles_from_allocator`, both dtypes | configurable; pass |
| `model_variant`; architecture width/heads | Approved selection; derived identity | small/base/large/giant | Same test, four variants; architecture tests | configurable selection; artifact-bound dimensions; pass |
| PATCH_PX and RGB channels | Artifact-sized convolution | Existing GPU profiles/N063 | Warm-up and geometry cases | artifact-bound; pass |
| Two tokens, one patch, zeros | Fixed minimal synthetic protocol | N063, no tuning knob | Warm-up ownership/operation tests | protocol-bound; pass |
| `attention_implementation`; operation families | Only eager; configured dtype | Existing profiles | Warm-up family and invalid-profile cases | configurable selection; artifact-bound algorithm; pass |
| Pre/post allocated/reserved zero | No bypass/tolerance | N063 | `fix2_warmup_cannot_hide_allocator_ownership` | safety-bound; pass |
| Final allocator/free comparisons | <= allocator baseline; >= free baseline | Existing GPU profiles | `fix2_gpu_warmed_baseline_remains_strict`, release faults | safety-bound; CPU pass, live not_run |
| Model/thread/cleanup order | All owners; first interrupt; nonzero failure | Existing device/cpu_threads | Close/constructor/pilot/peak/CLI cases plus new combinations | safety-bound; pass in original scope |
| Required implementation commit / GPU schema | Full lowercase 40-hex, HEAD, complete map | PM command | Full-binding attacks; real snapshot; startup bypass | configurable input; protocol-bound fields/trees; **F1: defective enforcement** |
| LF hash/profile basis | Canonical text vs committed blobs; binary exact branch | Five committed evaluation profiles | Real full-map LF/CRLF; profile CRLF tests | protocol-bound; pass |
| Predecessor path/digest; archival base | Fixed byte digest and identity | Four task-listed immutable records | Missing/changed/whitespace/wrong-identity and pre-artifact refusal | artifact-bound; synthetic pass; historical reads not_run |
| Root/worktree/output directories | Git top-level, contained/no links, fresh worktree, exclusive JSON | PM command; existing cache paths | Binding/path/output tests; child parameters; setup probes | configurable roots; safety-bound containment; artifact-bound attempt; **F2/R1** |
| Driver timeout | Positive finite in run_gpu | PM 10 s | Invalid deadline tests; header override 0.7 s | configurable; pass; post-exit native timeout not qualified |
| Visible GPU ID | Nonnegative parameter; exactly one visible device | PM ID 0 | Header override ID 3; two-device refusal | configurable; pass with doubles |
| Offline/cache/temp/child isolation | Explicit child, local dirs/env | Exact PM script | Full-script setup-failure child; caller state assertions | configurable paths; safety-bound isolation; pass except F1 startup boundary |
| Post-exit memory protocol | After run; error/nonzero/N/A refuses | PM script | Exact segment CPU doubles; five exit/memory cases | safety-bound; CPU pass; physical gate not_run |
| Dummy residency/mutations/pixels | Test-owned only | Labelled tests/probes | Independent handle/allocator bytes; 1 -> 15 pixels | test-only; no live claim |

Schema versions, owner/stage names, argparse choices, Git mode/hex checks and report vocabulary are protocol-bound; mandatory no-link, exclusive-file, zero-memory and first-interrupt rules are safety-bound. Predecessor/attempt identities are artifact-bound. Probe numerics are test-only. No new hidden material model default or ignored N4 setting was found. The enforcement defect in the complete-identity row is blocking, regardless of the claimed literal classification.

## not_run

GPU/model/artifact loading, actual warm-up/dispatch/VRAM release, live post-exit nvidia-smi, any variant, quality/precision/performance acceptance; protected historical calibration reads/hashes; CPU pilot/freeze regeneration; provider/network/download/install; Linux/CI/full suite; ruff/mypy/author-mutant replay; real worktree creation or full PM GPU command; concurrent hostile mutation/hostile installed environment; commit/push. The PM's separate running experiment is not review evidence and was not inspected. CPU doubles do not qualify GPU release.

## Handoff

- **Current status:** FAIL, round 2 complete. F1 blocks complete execution identity; F2 blocks immutable log preservation. R1 is non-blocking cleanup work. PM owns the last-round accept/residual/redesign decision; wrong authorization/data loss must be resolved.
- **What was already done:** Reviewed the exact delta and five merged items; passed 276 authorized tests; reproduced original attack/refusal and full-map CRLF identity; proved persistent startup bypass in seal/run, pre-verification bootstrap execution and Tee log clobber; checked nested interrupts, child isolation and exit-code failures; audited all changed operational rows.
- **What the next agent must do:** PM merges independent findings, establishes a trusted launch invariant and create-only process-exit logging, decides setup-worktree retention, and preserves any existing GPU attempt/results. Keep live acceptance separate; use a new task/design if required by the two-round policy. Do not infer GPU qualification from this report.
- **What must not be repeated:** Do not alter/regenerate historical CPU/GPU evidence, reuse attempts, widen the warm-up baseline after model load, relax memory checks, touch the separate running worktree/secrets, run unapproved GPU/provider/network actions, repeat the full suite/unchanged mutants or publish this review automatically.

**Cleanup:** automatic approval review rejected native PowerShell recursive deletion of the exact, resolved reviewer-owned `.tmp/review-n4fix2` root with **"blocked by policy"**, before execution. No alternate deletion method or escalation was attempted. The no-follow inventory found zero reparse points, 1,611 files, 724 directories and **8,452,449 logical bytes**; **zero bytes reclaimed**. Scratch remains for PM cleanup. Thirteen small cited source/log/result files plus the inventory are retained separately in `.tmp/review-n4fix2-evidence/`. All reviewer-started synchronous children completed; no server, model worker or real worktree was started.

**Final Git state:** while this review was finishing, PM moved HEAD to `5cf7943b118eb8707cad3bbcebffe458992d788d` by adding only `tasks/R3_N4_RELEASE_FIX2_REVIEW_CLAUDE.md`. Its contents were not read. `git diff 6bda5a3..HEAD -- src scripts configs tests/unit/test_n4_preservation.py tests/unit/test_evidence_hash_scopes.py` is empty, so the reviewed runtime/test bytes remain exactly the requested delta; no redundant test rerun. Branch is `r3-bounded-drift-20261006`; `git diff --quiet` and `git diff --cached --quiet` both return 0. The only non-ignored untracked path is this review document. No commit or push by this reviewer. The candidate delta's `git diff --check` passes. Retained evidence is 14 files, 25,850 bytes before this final report update.
