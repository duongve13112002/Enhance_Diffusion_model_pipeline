# R3-N4 GPU release fix: independent review (Claude second reviewer, decision 176c)

Reviewer: Claude Sonnet 5.5 (agent review under user delegation). Delta: `4eece4a..1b76258` in worktree `.tmp/worktrees/r3-bounded-drift`. No GPU, model load, download, network or provider call; `.secrets/` never opened. The parallel Sol review was not read.

## Verdict: FAIL (one P2 on the continuation package; the code delta itself is correct)

- `release_cuda`, `LocalMetrics.close` and the `run_gpu` finally block are correct and fail closed on every exit path I traced. Ordering matches upstream torch's own leak checker.
- The proposed continuation cannot be expected to satisfy its own acceptance gate: the strict device-free check will, by the PM report's own numbers, still fail after the 32 MiB workspace is freed (F1). Fix the criterion decision before spending the GPU attempt.

## Findings

| ID | Sev | Class | Location | Status |
|---|---|---|---|---|
| F1 | P2 | Acceptance criterion cannot be met in-process (physical vs allocator release) | `src/image_correction/n4_gpu.py:252-255`; task file lines 2106-2107 | reasoned, from raw report arithmetic |
| F2 | P3 | Evidence binding: stale commit recorded in an immutable seal | task file line 2088 | reproduced |
| F3 | P3 | PowerShell block side effects and an automatic-variable clobber | task file lines 2012-2048, 2059 | reproduced |
| F4 | P3 | Binding hashes bind CRLF working-tree bytes, not the committed blobs | binding artifact; task file lines 1989, 2061 | reproduced |
| F5 | P3 | Code closure does not cover every executed local module; binding checked only before and after, not at run start | task file lines 2025-2096 | reproduced |

### F1 (P2) Device-free baseline check will fail again after the workspace fix

- **Steps:** read the PM report `r3-n4-gpu/.tmp/calibration/r3p-n4-gpu-small-report-20261008-r3.json`. `vram_before.free_bytes` = 7353663488; `vram_after.free_bytes` = 7280263168; delta = 73,400,320 bytes (70 MiB). `vram_after.reserved_bytes` = 33,554,432 (the cuBLAS workspace, allocator-held).
- **Observed:** only 32 MiB of the 70 MiB device-free shortfall is allocator-owned. The remaining 39,845,888 bytes (38 MiB) are not in the caching allocator (not allocated, not reserved). They are the CUDA library residency created after the baseline was taken (cuBLAS/cuDNN handles and lazily loaded kernel modules), which persists until process exit; `nvidia-smi` showed 0 MiB only after exit.
- **Expected:** a fix for this run should be able to reach `device_free_returned_to_baseline: true`. With `release_cuda` working perfectly, `after.free_bytes` is about 7,313,817,600, still about 38 MiB below `before.free_bytes` (7,353,663,488), so `device_released` is False, `status` becomes `failed_release`, exit code 3, and the block's own post-run assert (`device_free_returned_to_baseline is True`, line 2107) fails.
- **Corroboration:** upstream torch's leak checker, `torch/testing/_internal/common_utils.py:3088-3101`, gates on `memory_allocated` only and states that driver memory always has some bytes in use (context size). The doubles cannot see this: `workspace_double` and `test_gpu_finally_releases_workspace_double` model `mem_get_info` as `total - reserved` with no non-allocator residency, so every success path asserts `device_free_returned_to_baseline is True`, which the real runtime cannot produce.
- **Wrong outcome:** the PM spends the single run of a new continuation seal and gets `failed_release` again, plus an outer report that discards the "released" allocator result. Note the pilot metrics file is still written (the allocator check in `close` would pass), so metrics are not lost; the run is just labelled failed.
- **Minimal fix (PM/user decision, do not loosen silently):** keep allocator allocated/reserved strict, and either (a) take the device-free baseline after a documented warm-up that creates the cuBLAS/cuDNN handles and loads the kernels (then clear workspaces and empty the cache) so library residency is inside the baseline, or (b) make the in-process device-free value diagnostic only and gate physical release on a PM-measured after-exit `nvidia-smi` plus allocator zero, recorded in the report. Add a double where `mem_get_info` includes a fixed non-allocator residual, so the chosen criterion is tested.
- **Evidence limit:** the live outcome is a prediction; only a GPU run can prove it. The arithmetic and the upstream comment are the support. The author already lists this as a possible residual (task line 1939); this finding says it is the expected result, so the criterion should be decided before the attempt, not after.

### F2 (P3) Seal records the wrong implementation commit

- **Steps:** `git log --oneline -3` shows the fix is `1b76258`. The command block writes `release_fix_deviation.reviewed_implementation_base_commit = '4eece4aa...'` (line 2088) into a create-only (`'x'`) freeze.
- **Observed vs expected:** `4eece4a` does not contain `release_cuda`; the recorded commit should be `1b76258` (or the final accepted commit if review fixes land). The hash map is the real binding, so this is an audit-trail error only.
- **Fix:** update the constant to the final accepted commit before running; regenerate the binding and the three hard-coded constants if any file changes.

### F3 (P3) Block pitfalls when pasted into the PM's interactive shell

- `$profile = 'configs/evaluation/r3-n4-gpu-small.json'` (line 2059) silently overwrites the automatic `$PROFILE` variable. Reproduced in Windows PowerShell 5.1: after assignment `$PROFILE` returned the config path and `Get-Variable profile` showed `Options: None` (no read-only protection). Rename to `$gpuProfile`.
- `Set-Location -LiteralPath $gpuWt` and `$env:PYTHONPATH`, `TEMP`, `TMP`, `CUDA_VISIBLE_DEVICES`, `HF_*`, `TRANSFORMERS_OFFLINE`, `PYTHONNOUSERSITE` persist after the block (reproduced: `Set-Location` in a called scope persists). A later Python or pytest in the same PM shell would import `image_correction` from `r3-n4-gpu-releasefix/src` and write temp files there; any `throw` mid-block leaves this state half-set. Run the block as a child `powershell -NoProfile -File` (or `Push-Location` plus try/finally restoring env).
- The last Python snippet's exit code is checked (line 2120) and `$LASTEXITCODE` handling is otherwise correct; no non-ASCII characters in the block (scanned), so PS 5.1 stdin encoding is safe; the here-string terminators are at column 0.

### F4 (P3) The code-state hash and profile hash bind CRLF working-tree bytes

- **Steps:** `git ls-files --eol` shows `i/lf w/crlf attr/text eol=lf` for `configs/evaluation/r3-n4-archive-pilot.json` and the four `r3-n4-gpu-*.json` profiles (`core.autocrlf=true`). Hashes: `r3-n4-archive-pilot.json` working tree `67ed0648...` (bound) vs committed blob `a5471e5f...`; `r3-n4-gpu-small.json` working tree `a05c6e1b...` (bound, and the profile used by the failed r3 run) vs committed blob `d449f646...`.
- **Observed vs expected:** `gpu_code_state_sha256 42f72ed1...` and the profile hash are not derivable from commit `1b76258` on a clean LF checkout (Linux, CI, a fresh clone with `eol=lf`). On this machine the block works only because `Copy-Item` copies bytes verbatim; it would stop matching after any re-materialisation. Record this in the deviation, or normalise before sealing.
- All 15 bound files equal the HEAD blobs except the config JSON files (python and text files verified byte-equal to HEAD); the binding artifact matches the working tree (`binding == worktree`, code SHA reproduced as `42f72ed1...`).

### F5 (P3) Closure completeness and binding timing

- **Steps:** AST import walk from `scripts/n4_gpu_comparison.py`, `scripts/n4_preservation_pilot.py` and `n4_gpu.py` gives 23 executed local files; 13 are not in the 15-path closure: `src/image_correction/__init__.py`, `bounded_drift.py`, `bounded_drift_metrics.py`, `contracts.py`, `deterministic_composite.py`, `editor_contracts.py`, `flux_prompt_contract.py`, `image_headers.py`, `immutables.py`, `masking.py`, `qwen_prompt_contract.py`, `references.py`, `technical_verifier.py`. `git diff 0e83fa6..HEAD` for all 13 is empty, so the detached copy at `0e83fa6` runs identical bytes today. Installed package bytes (torch, transformers, pytorch-msssim) are version-pinned by `package_versions`, not hashed.
- The `closure == binding` assert (lines 2076-2082) runs before the run; `run_pilot` recomputes the closure at start and end but never compares it to the seal (task line 1976), so a byte swap between the assert and the pilot start is detected only by the post-run assert (line 2112), after GPU use. Adding `git status --porcelain` (expecting only the 15 copied paths) before `run` would close the clean-tree assumption.
- The deviation constants `prior_failed_gpu_report_sha256` (`5c91266a...`) and `primary_cpu_report_sha256` (`6a292bcf...`) are not verified inside the block. I verified both against the files (they match), and the CPU freeze `bdb921d9...`, CPU profile `80851683...`, preregistration `b71c0246...`, review `6614e2ea...`, GPU profile `a05c6e1b...` all match the block's constants.

## Non-blocking notes

- `release_cuda` builds its operation tuple eagerly, so a torch object lacking `cuda.synchronize` or `cuda.empty_cache` raises `AttributeError` before any step runs (still fail-closed; unrealistic).
- If one step fails with an exception and another with `KeyboardInterrupt`, the interrupt is raised and the earlier failure is not chained (still `failed_release`).
- Thread affinity: the installed header (`include/ATen/cuda/CUDAContextLight.h:90-98`) shows the cuBLAS/cuBLASLt workspace maps are global (`WorkspaceMapWithMutex`), so the clear is not thread-bound; N4 runs synchronously on one thread anyway. Upstream order `gc.collect()`, `_cuda_clearCublasWorkspaces()`, `empty_cache()` (common_utils.py:3109-3111) equals this implementation, plus a synchronize first.
- cuBLASLt and cuDNN coverage of the hook is not verifiable from the wheel (compiled body not shipped). The failed run's residue was exactly the 32 MiB cuBLAS default and nothing else, so no other allocator-held residue was observed.
- With `CUDA_VISIBLE_DEVICES=-1` the hook is callable and returns `None` with `torch.cuda.is_initialized()` False before and after (torch 2.14.0+cu130, my own probe). In production the release is only reachable after `cuda_memory` has initialised CUDA, so the uninitialised case cannot occur there.
- `n4_preservation.py` differs from the frozen CPU snapshot by +221/-50 lines and `n4_pilot.py` by +49/-5, but this is pre-delta GPU wiring (reviewed in earlier tasks), not part of this delta; the delta itself touches only the release path.

## Coverage table

| Dimension | How checked | Result |
|---|---|---|
| Correctness of `release_cuda` | read source, traced all four steps and failure aggregation, compared to torch common_utils.py | no defect |
| Exit paths reporting success after a failed or skipped step | traced `close` (cuda, baseline None, transfer failure, interrupt) and `run_gpu` finally (peak failure, release failure, interrupt, `before` None, `available` False) | none found; all end `failed_release` or raise |
| Ordering gc, sync, clear, empty_cache, measure | source, upstream torch, event-order tests | correct |
| CUDA never initialised | probe with CUDA hidden; reachability reasoning | safe, unreachable in production |
| Thread affinity, other workspaces | installed header, report numbers | no defect; cuBLASLt/cuDNN coverage unverified (note) |
| Strict allocated/reserved/free checks unchanged | diff | unchanged; F1 on achievability |
| Continuation seal and command block | read block, hashed every constant, AST closure walk, PowerShell probe | F1-F5 |
| Evidence preservation | new worktree, create-only outputs, constants vs files | preserved; no step rewrites existing evidence |
| Configuration audit | diff literal scan; table rows vs code; named tests exist (`close_workspace_failure_remains_strict_double`, `gpu_finally_releases_workspace_double`, `workspace_release_attempts_all_owners_double`, `close_releases_live_workspace_double`, plus existing four) | complete; no new user setting; literals correctly classified |
| Lifecycle and cleanup | read finally nesting and idempotent `close`; double close count test | no defect |
| Tests | ran `tests/unit/test_n4_preservation.py` (171 passed, -n 2) and 3 mutants | adequate for allocator residue; blind to non-allocator residency (F1) |
| Docs | task file consistency | stale "HEAD remains 4eece4a" (superseded by commit 1b76258), see F2 |
| Secrets, network, GPU | none touched | n/a |

## Mutants (own, focused tests only, -n 2)

| Mutant | Change | Result |
|---|---|---|
| M1 swallow failures | `if failures:` to `if False:` in `release_cuda` | killed, 11 failed |
| M2 empty before clear | swap `empty_cache` and `_cuda_clearCublasWorkspaces` order | killed, 31 failed |
| M3 peak failure skips release | remove the nested `finally` in `run_gpu` | killed, 4 failed |

## not_run

Live GPU, model load, nvidia-smi, any variant run; Linux/CI, full suite, ruff/mypy (author ran once; no concrete suspicion); upstream C++ source; Hypothesis explore profile (no grammar or parser in the delta); author's four mutants (superseded by mine on different lines); the Sol review (not read).

## Command record

`PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=<wt>/src CUDA_VISIBLE_DEVICES=-1 .venv/Scripts/python.exe -B -m pytest tests/unit/test_n4_preservation.py -n 2 -o pythonpath=<wt>/src --basetemp=<wt>/.tmp/review-n4fix-claude/base -p no:cacheprovider -q` gave `171 passed in 12.33s`, import origin asserted as `<wt>/src/image_correction/__init__.py`. Mutant runs used `-k "workspace or release or cuda_lifecycle or gpu_reporting"` against a mutated copy of `src/` with `-o pythonpath=<copy>/src`, origin printed per mutant. Labels: unit (CPU doubles), CPU probe, reasoned analysis; nothing GPU live.

## Handoff

- **Current status:** REVIEWING complete; verdict FAIL on the continuation package (F1), code delta sound.
- **What was already done:** all dimensions checked in one pass; constants in the PM block verified against the files; scratch removed.
- **What the next agent must do:** PM decides the device-free criterion (F1 option a or b) and, if a fix lands, updates the tests (non-allocator residual in the double) and regenerates the binding plus the hard-coded constants; fix F2/F3 in the block (commit constant, `$gpuProfile`, child shell), record F4/F5 in the deviation or add the `git status --porcelain` and prior-evidence hash checks; then run the small variant once.
- **What must not be repeated:** the 171-test run, my three mutants, the closure probe and PM-block hash comparison; do not re-run the same continuation before the F1 decision, and do not relax the allocated/reserved checks.
