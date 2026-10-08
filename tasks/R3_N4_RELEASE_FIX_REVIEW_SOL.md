# R3-N4 release-fix independent review

**VERDICT: FAIL.** The workspace-release implementation passes the permitted CPU regressions, but the proposed continuation does not bind all executable repository bytes, and cleanup can lose an earlier interrupt. Do not qualify or execute the proposed continuation as fully bound until PM triage resolves the findings below. No live GPU release result is claimed.

- Assignment: fresh reviewer, GPT-6.1 Sol, high effort; 2026-10-08. The following Claude review remains independent and PM-owned.
- Reviewed commit: `1b762585b84e51f81c86ecf6878e4b7bda84825f`; delta `4eece4aa90b21903d000a31c2de9c72916397a4c..1b762585b84e51f81c86ecf6878e4b7bda84825f`.
- Branch: `r3-bounded-drift-20261006`; clean tracked assignment start. Only this new review document is added; existing tracked files, index, CPU/GPU evidence, models and canonical environment are unchanged. No commit or push.
- Review plan: inspect the four-file delta, all N4 owners/callers/settings and binding commands; verify installed declarations offline; run the allowed N4 test module, synthetic failure/binding probes and bounded mutations; preserve a small evidence bundle and attempt owned scratch cleanup.
- Configuration impact of review: None. This review changes no runtime, configuration, profile, dependency or operational setting. The candidate's audit is checked row by row below.
- Evidence: [.tmp/calibration/r3p-n4-release-fix-review-sol-20261008.json](../.tmp/calibration/r3p-n4-release-fix-review-sol-20261008.json), containing actual results, test output, exact mutant argv/replacements, probe source and no-follow scratch inventory. All probes are labelled CPU doubles or CPU-only metadata/API queries.

## Findings by defect class

### F1 — Execution and ancestor identity are incompletely bound

**F1a — P1 / high: the declared execution closure omits executable repository dependencies.**

- Locations: `tasks/R3_BOUNDED_DRIFT_TASK.md:1978`, `:2077`, `:2081`, `:2112`, `:2115`; inherited closure definition `src/image_correction/n4_pilot.py:48`; concrete omitted execution `src/image_correction/bounded_drift_calibration.py:1649` → `src/image_correction/masking.py:135`.
- Root cause: the new proposal equates the existing manually enumerated `CODE_FILES` plus three files with the GPU execution closure. That list includes tests and unused entrypoints but omits transitive executable imports. Comparing a report against that same list cannot detect changed omitted code. The new manual fields being ignored by runtime is expressly disclosed at task lines 2001/2125; that disclosure is honest, but does not repair the incomplete operator check.
- Reproduction: copy the repository Python package and all fifteen bound files into reviewer-owned scratch. Append a wrapper to the unbound `masking.py` validator that returns an inverted binary PNG. Assert every declared file hash equals the proposed binding before and after execution. In a fresh canonical-Python child with an asserted copied-package origin, call the real `n4_pilot.decode_mask` with a 4×4 synthetic PNG containing one selected pixel.
- Observed: all fifteen declared hashes still match; the GPU-path decoder selects **15 pixels instead of 1**. The child's import origin is correct. No GPU or model is involved. The identical map comparisons used by the PM pre/post blocks therefore accept different executable bytes. **Reproduced.** This demonstrates a persistent omission; no transient file-swap race is required.
- Expected: a continuation accepted as binding the GPU execution must detect changed executable mask interpretation and every other repository dependency that it executes.
- Sibling sweep: importing the GPU module loads seventeen repository modules absent from the map: `__init__.py`, `bounded_drift.py`, `bounded_drift_metrics.py`, `contracts.py`, `deterministic_composite.py`, `editor_contracts.py`, `flux_prompt_contract.py`, `image_headers.py`, `immutables.py`, `masking.py`, `qwen21_artifacts.py`, `qwen_prompt_contract.py`, `references.py`, `sam3_contracts.py`, `secrets.py`, `technical_verifier.py`, `windows_acl_adapter.py`. Listing the source module `secrets.py` does not entail inspecting the credential directory `.secrets/`; no credential inspection occurred. Current unbound tracked files equal the inherited base (`git diff 0e83fa6..1b76258 -- src/image_correction` lists only the three N4 modules), but the proposed binding cannot enforce that fact or detect changes in the fresh copy.
- Additional sibling boundary: the command runs `scripts/n4_gpu_comparison.py seal` at task line 2066 **before** the manual code check, whose Python block itself imports `n4_pilot` before hashing. The only package-origin assertion identifies the package directory, not every executable file. Before/after disk hashes also cannot establish that already-imported bytes equal later disk bytes when mutation is allowed. Failure reports omit execution-file closure. These are reasoned limits, not additional demonstrated GPU events.
- Minimal fix: bind a complete repository execution/import closure, or a fully hashed isolated repository-source snapshot, to an independently fixed expected digest; verify it before the first Python `seal`/`run` import and record the same identity in successful and failed evidence. Ensure the executed snapshot cannot change between verification and import/use. Update the report/PM comparisons consistently and add the omitted-validator attack regression. A versioned enforcement redesign may remain a separate P3 task, but the current command must not be accepted as meeting the requested complete-code-binding gate.

**F1b — P2 / medium: the PM command asserts ancestor-report identities without checking their bytes.**

- Locations: `tasks/R3_BOUNDED_DRIFT_TASK.md:2088`–`:2091`; surrounding preflight `:2053`–`:2063` and postflight `:2104`–`:2117`.
- Root cause: the continuation's deviation writes literal `prior_failed_gpu_report_sha256` and `primary_cpu_report_sha256` values. The command checks the CPU freeze/profile and current profile/code files, but never reads and checks the two reports against those literals. The new run copy does not contain either report and no canonical report path is checked. Runtime and postflight ignore the deviation identities.
- Steps: change or remove a predecessor report after preparation while retaining the freeze/profile/code bytes, then follow the printed command. No step checks the affected report, so the final seal still asserts its old identity. This command-level outcome is **reasoned from every pre/post check**; historical reports were never changed in this review. A separate synthetic `run_pilot` probe accepted a seal with all-zero code and ancestor identity fields and produced `diagnostics_only`, confirming the disclosed lack of runtime enforcement.
- Observed versus expected: the command can publish a continuation claiming ancestor-report hashes without verifying their current existence/content; expected is an explicit preflight check of both immutable predecessor records, plus the CPU report's own freeze/profile identity, before constructing the continuation.
- Sibling sweep: CPU freeze and CPU profile hashes are explicitly checked; preregistration/review and archive/row identities are checked by `run_pilot`/ingestion; artifact/profile identity is validated. The CPU report and failed GPU report are the uncovered ancestor records. Adding an arbitrary deviation field changes the attempt digest but is not independent authorization or validation.
- Minimal fix: add the exact read-only canonical paths and mandatory expected SHA-256 checks for both predecessor reports before seal creation; validate their freeze/profile/status references. Preserve them and their attempts unchanged. Record the reviewed implementation commit separately from the archival base, rather than leaving only the pre-fix implementation base in the deviation. This review independently verified the currently expected report bytes, so this is a missing continuation check, not a claim of present evidence corruption.

### F2 — Cleanup scopes lose first-interrupt/error precedence

**P2 / medium: nested owner cleanup replaces an earlier KeyboardInterrupt with a later cleanup error.**

- Locations: `src/image_correction/n4_preservation.py:590`, `:665`, `:670`, `:677`; sibling `src/image_correction/n4_pilot.py:429`; changed wrapper `src/image_correction/n4_gpu.py:244`–`:260`; claimed first-interrupt behavior `tasks/R3_BOUNDED_DRIFT_TASK.md:1925`.
- Root cause: `release_cuda` aggregates its own four steps and preserves its own first interrupt, but the surrounding constructor/model-transfer/thread-restore/pilot/peak scopes use ordinary nested `finally`. A later failure raised by the new helper overrides the already-active interrupt. The wrapper then projects only the replacement exception into its report, losing the earlier event from the report's structured fields.
- Reproductions, all CPU doubles:
  1. `model.to(device='cpu')` raises a specific `KeyboardInterrupt`; workspace clearing subsequently raises `RuntimeError`. `LocalMetrics.close()` raises **N4ReleaseError**, not that interrupt. Every release operation still runs.
  2. The same move interrupt followed by failing thread restoration raises **RuntimeError**; CUDA cleanup succeeds, but the interrupt is replaced.
  3. The real `run_pilot` body receives `KeyboardInterrupt` from a labelled extractor; backend close raises `N4ReleaseError`. The caller receives **N4ReleaseError**.
  4. Wrapper peak measurement raises `KeyboardInterrupt`; its release helper encounters a missing hook. The serialized report is `failed_release`, with `release_error='N4ReleaseError'` and `error=null`; the peak interrupt is absent from structured evidence.
- Observed versus expected: the original interrupt is not propagated or retained in the structured report after later cleanup failure. Expected: attempt every owner, preserve first-interrupt precedence across the entire ownership scope, and retain ordered cleanup failures separately. **Reproduced.** These paths remain fail-closed for GPU continuation; the defect concerns cancellation/error identity, not a success status in these probes.
- Sibling sweep: helper-only multiple failures correctly execute `gc → sync → workspace → empty` and re-raise the exact first interrupt object. Successful close executes `model CPU → threads → gc → sync → workspace → empty → measurement sync` on the calling/inference thread. Existing tests cover a single failure at each helper step and a transfer interrupt with successful subsequent cleanup, but not the cross-scope combinations above. Constructor and pilot `finally` have the same inherited precedence structure; adding workspace-release failure introduces another replacement source. Outer model execution interruption followed by wrapper cleanup failure retains the primary `error` field; peak interruption has no such field.
- Minimal fix: collect the primary exception and each cleanup failure at the owner boundary; finish every release step, then propagate the first interrupt (with deterministic cleanup diagnostics). For the GPU report, preserve the first interrupt/error separately while keeping `failed_release` and a nonzero CLI result whenever any release step fails. Add tracked cross-scope multi-failure regressions rather than only single-step cases.

## Coverage and sibling sweep

| Dimension / path | Evidence and result |
|---|---|
| Scope / four-file delta | Runtime edits limited to the helper and two release call sites; test metadata fixtures now construct test-owned incomplete manifests. No profile, metric, model, permission or dependency change. |
| Constructor load/transfer/eval failures | BaseException catch invokes close; both dtypes and partial load/transfer/forward/OOM exercised by tracked doubles. Cross-scope interrupt precedence fails F2. |
| Success / no-op close | Model reference removed and old thread count restored; ordered same-thread cleanup reproduced. Repeated successful close is idempotent. |
| Failed close state | Inherited `closed=True` before cleanup means another close returns None after an unsuccessful first close; reproduced. Normal pilot/wrapper retains the first failure and cannot turn this into run success. Keep as a fail-closed residual; do not use repeated close as release proof. |
| Tensor/extract ownership | `extract_many` drops pixel/mean/std/result locals in finally and returns CPU NumPy copies; MS-SSIM explicitly runs CPU/FP32. No extra N4 CUDA owner found. Native traceback/tensor retention remains live-unverified. |
| Helper cleanup failures | All four operation bodies attempted after Exception/KeyboardInterrupt; missing/noncallable hook raises N4ReleaseError. Multiple helper failures preserve first interrupt; enclosing scopes fail F2. |
| Wrapper setup/driver/run failures | Admitted CUDA paths enter finally. Failure before usable baseline cannot pass release (`before is None`); no-CUDA/two-visible-device paths perform no N4 model inference. |
| Peak measurement failure | Cleanup still executes via nested finally; single peak interrupt seals failed_release. Combined peak/release failure loses interrupt identity, F2. |
| Strict process allocator | Exact `allocated_after <= allocated_before` AND `reserved_after <= reserved_before` unchanged in both owners. Persistent allocated/reserved residues refuse. Order mutant rejects held reservation. |
| Strict device free bytes | Exact `free_after >= free_before` unchanged in wrapper; independent device residue fails. No tolerance, workspace-size change or success on missing measurement. |
| CUDA not initialized / CPU route | Installed private hook returns None and leaves initialized=False. CPU close avoids CUDA helper when no baseline; skipped_no_cuda double covered. Entire helper deliberately not invoked against real uninitialized CUDA because synchronize could initialize it. |
| Thread affinity / concurrency | N4 model use and both cleanups are synchronous in one invocation; helper creates no thread/worker. Fake operation thread IDs equal caller. No concurrency/topology change or multi-GPU claim. |
| cuBLAS / cuBLASLt / cuDNN | Installed declarations and default queries checked; exact native clear-body and live library release unavailable offline. No speculative cache clearing or backend tuning. See research limits below. |
| Freeze/report immutability | Actual CPU freeze, CPU report, failed r3 GPU report and all thirteen CPU source-snapshot hashes verified unchanged. Current fifteen-file proposed binding matches candidate bytes. F1 concerns completeness/acceptance checks. |
| Continuation deviation / one-attempt evidence | Proposed fresh detached base and new create-only seal/output names preserve original attempts and CPU identity. Deviation/manual-enforcement caveat is explicit. Do not treat ignored code fields or arbitrary fresh digests as runtime authority. |
| PM paths / commands | Project/source/new GPU-copy paths, canonical interpreter, inherited base, forward-slash source path, worktree TEMP/cache/offline settings, small profile and metrics-report path are consistent. Copy only builds a fresh worktree; create-only seed/final/report operations do not rewrite primary evidence. Missing/late checks are F1. |
| PM command syntax | PowerShell AST: 0 errors; both embedded Python blocks AST-parse. No command preparation/seal/run was executed. Python postchecks run after process exit and stop remaining variants. Temperature/process inspection remains manual. |
| Report/CLI failures | Missing hook and release interrupt produce failed_release; main returns 3 for nonsuccess. Status-promotion mutant killed. Wrapper cleanup measurements absent after an exception remain null, not falsely successful. |
| Security / external APIs / platform | Private torch symbol explicitly version-bound; no network/install/provider/GPU/secret call. All scratch belongs to this worktree. Windows CPU results only; no Linux/CI equivalence claim. |
| Documentation / configuration | Instantiated brief/impact, plan, research table, literal audit and four labels exist in candidate handoff. Major semantic inaccuracies are the complete-closure and cross-scope-interrupt claims identified above. Central docs remain PM-owned. |

## Offline research evidence

| Source / version | Verified finding | Evidence class / limit |
|---|---|---|
| Canonical Python 3.12.10, pip metadata 25.0.1 | Interpreter is project `.venv/Scripts/python.exe`; user site disabled; asserted this-worktree or copied-source package origin. No environment mutation. | Real CPU runtime/metadata |
| Torch 2.14.0+cu130, Git `08187d9e0fba026dc8217405802ab5381dc88d90`, CUDA build 13.0 | Callable `_C._cuda_clearCublasWorkspaces() -> None`; installed `_C/__init__.pyi:11601`. Hook call returns None without CUDA initialization. | Installed declaration and CPU-only API experiment; not GPU release |
| Installed `torch/backends/cuda/__init__.py:340` / `:359` / `:399` | Queries return cuBLAS **33,554,432** bytes and Lt **1,048,576** bytes. Docs describe default unified Lt workspace reuse on open-source CUDA builds. | Raw installed Python and queries; no claim actual Lt allocation occurred |
| Installed `ATen/cuda/CUDAContextLight.h:90`–`:105` | Declares clear functions and separate cuBLAS/cuBLASLt DataPtr workspace maps; does not expose compiled clear implementation. | Raw header; full native clearing coverage unavailable |
| Installed CUDA `empty_cache` source | Frees unoccupied allocator cache with initialized-CUDA guard; does not release live workspace ownership by itself. | Raw installed Python / labelled residue doubles |
| Installed DINOv2 Transformers 5.17.0 implementation | Patch embedding uses Conv2d; eager attention uses matmul/Linear. Thus cuDNN and BLAS paths are relevant. MS-SSIM stays CPU. `_cudnn_clear_dropout_state` declaration exists, but is not proof of a convolution-workspace/plan release API or a required N4 cleanup operation. No FFT path found. | Code inspection; no active cuDNN/Lt measurement |
| PM failed GPU report | Allocated and reserved after close are both 32 MiB; device free is **73,400,320 bytes** below baseline. Installed cuBLAS default matches residue exactly. | Verified historical evidence; BLAS causal attribution is inference, not live proof. Clearing 32 MiB alone does not demonstrate the separate free-byte check will pass. |

No upstream source was fetched. The private API's native implementation and cuBLASLt/cuDNN release qualification remain `not_run`; the handoff correctly distinguishes these limits. They are not converted into speculative defects or a GPU PASS.

## Configuration audit

Rows correspond to the candidate handoff audit at `tasks/R3_BOUNDED_DRIFT_TASK.md:1945`. All named tracked tests below ran in the permitted module; no new profile override was introduced by the fix.

| Operational value/behavior | Configuration / validation | Example/profile | Test / review result | Literal class |
|---|---|---|---|---|
| Required workspace release | No configurable bypass; callable required | Four explicit CUDA evaluation profiles | `close_workspace_failure_remains_strict_double`, `gpu_finally_releases_workspace_double`: pass | safety-bound |
| Private symbol / absence sentinel | Existing `package_versions.torch` pin; getattr/callable refusal | Existing torch 2.14.0+cu130 profiles | Missing C/API/noncallable cases pass; installed declaration checked | protocol-bound |
| Collect/sync/workspace/cache order | Fixed release ordering, not deployment policy | Same CUDA profiles | All-owner tests pass; reversed-order mutant killed; F2 across scopes | safety-bound |
| Device / CPU cleanup | `N4PilotSettings.device` strict enum | CPU archive and CUDA profiles | CPU options/cleanup and CUDA lifecycle/dtype tests pass | configurable |
| CPU move / model/reference/thread release | Existing `device`, `cpu_threads`; restore original threads | Same profiles | Transfer success/error/interrupt pass individually; combined errors fail F2 | safety-bound |
| Allocated/reserved comparison | Exact <= baseline; no tolerance | Same CUDA profiles | Persistent allocated/reserved cases pass; source unchanged | safety-bound |
| Device free comparison | Exact >= baseline; no tolerance | GPU wrapper profiles | `gpu_reporting_lifecycle_double[device_release]` and persist cases pass | safety-bound |
| Peak-observation failure | Nested finally requires cleanup | Same CUDA profiles | Peak cases pass individually; combined missing hook loses interrupt F2 | safety-bound |
| Stage names / report diagnostics | Additive protocol vocabulary; N4ReleaseError | Existing report-v1 | Serialized failure/missing-hook tests pass; status mutant killed | protocol-bound |
| Synthetic 32 MiB/errors/manifest nulls | Test-owned labelled fixtures only | Tests | CPU residue reproduced; pending-manifest tests independent of completed PM manifests | test-only |
| Proposed GPU code map/deviation | Manual seal additions; runtime ignores fields | Proposed small-only command | Current hashes match; omitted executable and ancestor checks fail F1 | protocol-bound fields; defective completeness/validation |

Model family/variant/task/format, provider/endpoint, artifact paths, dtype/topology, RAM/VRAM limits, workers/batch/concurrency, metric geometry/numerics/seeds, retries/deadlines and cache/temp/output directory configuration are unchanged by this delta. No hidden numerical deployment default or ignored new user setting was found. The protocol/safety labels do not exempt the F1/F2 defects.

## Tests, mutants and actual commands

Baseline: **171 passed, 12.78 s**, Windows CPU, two xdist workers; no skip in the permitted module. Author evidence sampled: four recorded mutant log digests match; M1's strict 32 MiB-residue failures and M4's wrapper regression assertions manually inspected. Author results are not reported as freshly rerun.

| Extra reviewer mutation/attack | Focused verification | Actual outcome |
|---|---|---|
| R1: reverse workspace-clear/empty-cache order | `test_close_releases_live_workspace_double`, copied source | **Killed: 3 failed**, 0.97 s; reserved residue remains, strict check refuses |
| R2: change wrapper release-exception status to diagnostics_only | `test_gpu_finally_releases_workspace_double`, copied source | **Killed: 10 failed, 6 passed**, 1.54 s; tracked report assertions reject false success |
| B1: invert mask validator in omitted repository file | Fifteen-file pre/post closure comparison and fresh copied-source child | **Undetected by proposed map**; selected pixels 1 → 15. Counted within the three-extra-attack budget; no other mutations |

Exact child argv, replacements and logs are in the evidence bundle. Mutants used `-n 0`, source copies and independent basetemps under `.tmp/review-n4fix`; original source never mutated. No unchanged author mutant was replayed. The successful probe was extended once to cover the pilot and peak sibling boundaries. One intervening inline rerun hit Windows quoting/SyntaxError before probe execution; the subsequent file-backed extended probe passed.

```powershell
$wt = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift'
$py = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = "$wt/src"
$env:TEMP = "$wt/.tmp/review-n4fix/temp"
$env:TMP = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = "$wt/.tmp/review-n4fix/hypothesis"
# Canonical interpreter, site and package origin verified before pytest.
$origin = "import sys, site, importlib.metadata; from pathlib import Path; import image_correction; assert Path(image_correction.__file__).parent == Path(sys.argv[1]) / 'image_correction'; assert not site.ENABLE_USER_SITE; print(sys.executable); print('pip', importlib.metadata.version('pip')); import pytest; sys.exit(pytest.main(sys.argv[2:]))"
& $py -B -c $origin "$wt/src" -o "pythonpath=$wt/src" -n 2 --basetemp="$wt/.tmp/review-n4fix/pytest" -p no:cacheprovider tests/unit/test_n4_preservation.py
& $py -B .tmp/review-n4fix/probes.py
& $py -B .tmp/review-n4fix/mutants.py
```

Each script and each Python child asserts its appropriate package origin; mutant children additionally override pytest `pythonpath` to the copied `src` with forward slashes. Parent/child TEMP and TMP remain in the reviewer-owned worktree root. Probe sources are preserved inside the small JSON evidence report for reproduction after scratch cleanup. `git diff --check 4eece4a 1b76258` passed. No broader tests or static tools were run.

## not_run and cleanup

- **not_run:** GPU context/model/inference/driver commands; all four GPU variants; active cuBLAS/cuBLASLt/cuDNN and physical VRAM release; process-exit temperature/VRAM observation; quality/performance; CPU pilot/new freeze; real archive pixel decoding (synthetic fixtures only); external source/network/download/provider/install calls; Linux/CI/full suite/other unit modules; actual PM worktree preparation/seal/run; Claude review; commit/push. These are prohibited or separately PM-owned, not inferred from doubles.
- CPU freeze SHA-256: `bdb921d9538eeb98c5086dda3548428ad589c999b9837f61b516b1be645ab2b7`; CPU report: `6a292bcfd7335055320245f02cf3fea2ce02f18817fa3b98b05d06c0cbee4ee3`; failed r3 GPU report: `5c91266a2b6e155754b2d2a868083b9fba1cf359eb481bfc7833cd64c546b3b4`. All verified from existing bytes; thirteen frozen CPU source files match. No historical evidence mutation.
- Automatic approval review rejected the native `Remove-Item -LiteralPath <verified owned root> -Recurse -Force` action with **"blocked by policy"**. No bypass or alternate deletion was attempted. Reviewer scratch remains at `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/.tmp/review-n4fix`: **2,086 files, 814 directories including root, 20,066,433 logical bytes, zero reparse points; zero bytes reclaimed**. The retained small calibration evidence bundle is separate from that scratch. No agent-started server/GPU process exists; all test/probe/mutant child calls completed.
- Existing tracked-file diff remains empty. New untracked deliverable: `tasks/R3_N4_RELEASE_FIX_REVIEW_SOL.md`. Evidence and scratch are ignored. No stage/commit/push.

## Handoff

- **Current status:** FAIL in CPU/source/binding review scope; live GPU release qualification not_run. Three concrete findings in two classes; GPU continuation requires PM triage and independent Claude review.
- **What was already done:** Read delta, N4 owners/callers/settings/handoff and installed torch source; 171 permitted tests passed; two focused release mutants killed; binding attack and interrupt combinations reproduced; original CPU and failed GPU hashes independently verified; small evidence saved; scratch deletion attempted and policy-rejected.
- **What the next agent must do:** Claude independently reviews this same candidate. PM merges/triages class findings, fixes complete execution/ancestor binding and cross-scope exception precedence or explicitly defers a narrowed fail-closed scope without claiming full binding. Add tracked regressions, review the delta, then consider a separately authorized small GPU run with unchanged strict checks. PM cleans the exact owned reviewer scratch when policy permits.
- **What must not be repeated:** No CPU pilot/freeze/source-snapshot or failed GPU report/attempt rewrite; no evidence deletion to retry; no tolerance/backend/workspace-size tuning; no remaining-variant loop; no secret/provider/network/GPU/install activity by reviewers; no unchanged mutant/full-suite replay without a new concern; no publication or tracked implementation changes from this review.
