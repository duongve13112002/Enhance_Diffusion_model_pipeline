# R3-N4 release fix 2: delta re-review (Claude second reviewer, round 2)

Reviewer: Claude (Sonnet 5.5), independent of the implementer (Codex Sol). Date 2026-10-08. Candidate: commit `6bda5a3` (delta `e368bb8..6bda5a3`). Scope: decision 112 point 5 (each merged item fixed or not, regressions in changed lines). No tracked file changed; no commit, push, GPU, model load, download, provider or network call; `.secrets/` never touched.

## Verdict: PASS

All five merged items are fixed. No P0-P2 finding. Nine non-blocking notes (P3 or lower) are listed for the PM; none needs a new attempt.

## Per-item disposition

| # | Merged item | Disposition | Evidence |
|---|---|---|---|
| 1 | Device-free baseline after a model-free warm-up, strict checks kept, post-exit gate | Fixed | Live report: warm-up pre free 7353663488 -> post 7313817600 (delta 39,845,888 B = exactly 38 MiB, the fix-1 unexplained shortfall), allocator 0/0 both sides; `vram_before` == `vram_after` (free 7313817600, allocator 0/0) after a 106,163,200 B allocated / 119,537,664 B reserved peak, so the check is not vacuous (the baseline moved by 38 MiB, the final value equals it to the byte, and a 106 MB model run happened between). Strict forms kept: allocator `<=` baseline, device free `>=` baseline (`n4_gpu.py` measure; `n4_preservation.py` close). Mutant M1 (1 GiB slack on the free-byte check) is killed by `test_fix2_gpu_warmed_baseline_remains_strict[device]`. Warm-up cannot hide a model-owned allocation: it runs before any model exists, requires allocator allocated == reserved == 0 before and after, and `LocalMetrics` re-runs it and baselines allocator at the second zero. |
| 2 | Enforced GPU code binding verified before first project import, recorded in success and failure reports | Fixed (see N1-N3 for scope notes) | Probes in a committed scratch copy of 6bda5a3 (`execution_binding`): clean accepted (264 files); assume-unchanged edit, skip-worktree edit, staged edit, untracked `sitecustomize.py`/`.pth`/`__pycache__/*.pyc`/`usercustomize.py`/`configs/*.local.yaml` and an ignored untracked file are all refused. Real bootstrap: dirty `masking.py` + `python -B scripts/n4_gpu_comparison.py run ...` exits 1 with "N4 pre-import binding refused", writes a `failed_binding` report (`model_loaded:false`, requested/expected commit), and a second run to the same output fails with `File exists` (no overwrite). Live report `gpu_execution` equals the seal's; `implementation_commit` = `6bda5a30d40e1b23973ba7767a643e6e7376d044` = the clean detached worktree HEAD; 264 blob hashes; `base_commit` 0e83fa6 kept separate. Metrics file digest `961428ae...` matches `pilot_report_sha256`. |
| 3 | Predecessor CPU and failed GPU report bytes at canonical paths | Fixed | Re-hashed both files now: `6a292bcf...ee4ee3` (CPU report) and `5c91266a...c3b4` (failed GPU report), equal to `PREDECESSORS` and to the live freeze/report `predecessors` block. CPU report must carry the supplied freeze digest and `device==cpu`; GPU report must be `failed_release`; bytes-only tamper is killed by `test_fix2_predecessor_bytes_verified_before_seal[changed]` (author) and the gate runs before the artifact reads in `seal_gpu`. |
| 4 | First-interrupt precedence across nested owners | Fixed | Own probe on the real `cleanup_step`/`finish_errors`: KI body + later KI cleanup -> first KI; Runtime body + KI cleanup -> the KI is raised `from` the first error with `n4_primary_error` = the first error; nested close -> pilot -> wrapper keeps the inner KI, the ordered owner list (`pilot_close.model_cpu`, `pilot_close.collect`, `later`) and `ValueError` as first error. Mutant M2 (disable interrupt selection) is killed by `test_workspace_release_attempts_all_owners_double[KeyboardInterrupt-collect]`. Wrapper keeps `report["interrupt"]`, `failed_release`, nonzero exit (3). |
| 5 | PM command as child PowerShell script, checkout-independent hashes | Fixed (see N2) | Script creates a fresh detached worktree at the commit, copies only the two hash-pinned CPU inputs, computes the GPU profile hash from LF-normalized committed bytes, runs seal then run, prints the post-exit `nvidia-smi` query before throwing on any run failure, never loops variants. Hash basis is committed blobs with CRLF normalized (`test_fix2_committed_hashes_are_checkout_eol_independent`). Live run exit 0 with the log lines in the PM handoff. |

## Findings (P0-P2)

None.

| Severity | Class | file:line | Steps | Observed vs expected | Status | Minimal fix |
|---|---|---|---|---|---|---|
| - | - | - | - | - | - | - |

## Non-blocking notes (not findings)

| ID | Note | Basis |
|---|---|---|
| N1 | The bootstrap executes `src/image_correction/n4_binding.py` and `scripts/n4_gpu_comparison.py` before either is verified; a tampered binding module would verify itself. The contract (N063) is a fresh clean detached checkout; the PM script creates one, so this is accepted. A manual run in a dirty checkout is not protected against a tampered binder. | reasoned (my probe loaded the module before tampering, so it refused) |
| N2 | `scripts/n4_gpu_release_fix2.ps1` runs from the r3-bounded-drift worktree, not from the checked-out commit; its bytes are neither compared to the commit blob nor recorded in the report. The live run used a clean 6bda5a3 worktree (git status clean), so the executed script equals the committed one. The log shows the real invocation added `-ExecutionPolicy Bypass`, which the documented command lacks (doc drift). Suggest the script compare `$PSCommandPath` to `git show <commit>:scripts/n4_gpu_release_fix2.ps1` and print the digest. | reasoned plus log |
| N3 | Unbound environment: the venv has three `.pth` files (`a1_coverage.pth`, `distutils-precedence.pth`, `__editable__.image_correction_pipeline-0.1.0.pth`; no `sitecustomize`/`usercustomize`) that run before the preflight; `PYTORCH_CUDA_ALLOC_CONF`, `CUDA_MODULE_LOADING` and `PYTHONSTARTUP` are not scrubbed or recorded in the report. The import-origin assertion in the entry script protects the package itself. Worth recording as environment provenance, not a defect. | probe (listing) plus reasoning |
| N4 | The post-exit `nvidia-smi --query-compute-apps` gate accepts empty output. Under WDDM that list may be empty regardless of live processes, so on this machine the gate may add little; the in-process device-free check is the real release evidence. An `memory.used` before/after comparison would be a stronger external check. | reasoned, not verified on this GPU (no GPU use allowed) |
| N5 | Mutant M3 survived: deleting the wrapper's `execution_postflight` `cleanup_step` in `run_gpu` leaves all 213 N4 tests green. The pilot's own post-run `verify_execution` still covers the success path; the failure-path drift record is untested. | reproduced (mutant) |
| N6 | Predecessor digests are verified at seal only (the run copies the seal's record) and the canonical paths name worktrees (`r3-bounded-drift`, `r3-n4-gpu`) the PM will remove after integration; re-sealing later needs archived paths and a new commit. | reasoned |
| N7 | `cleanup_step` flattening drops the exception object itself when it carries a stale `n4_cleanup_failures` (reproduced only by reusing one exception object across two scenarios in my probe; no production caller wraps such an object today). Sibling-sweep item for a future refactor. | reproduced in probe, no production path |
| N8 | When `verify_execution` fails inside `run_gpu`, the report's `gpu_execution` is the expected (sealed) map and no observed map is stored (only the pre-import failure report has `observed_gpu_execution`). The status is `failed` with the error type, so it is not misleading. | reasoned |
| N9 | Warm-up runs twice (wrapper, then `LocalMetrics`). Harmless (second `pre` must be zero and passed live); redundant GPU work only. | reasoned |

## Coverage

| Dimension | Checked | How |
|---|---|---|
| Correctness of changed lines | Yes | Read full delta of `n4_binding.py`, `n4_gpu.py`, `n4_pilot.py`, `n4_preservation.py`, `n4_gpu_comparison.py`, the PS1, N063 |
| Device-free vacuity / warm-up hiding | Yes | Live numbers compared (above), mutant M1, code path trace of both warm-ups |
| Binding completeness | Yes | 12 attack probes on a committed scratch copy, real bootstrap refusal run, file inventory (`git ls-tree`: only `src/image_correction`, `scripts`, `configs`; no non-`.py` files in `src`), startup-hook listing |
| Imports before check | Yes | Bootstrap is stdlib-only; `find_spec` and package import follow `preimport`; N1 caveat |
| CPU freeze inputs / predecessors | Yes | Re-hashed both predecessor reports and compared with code, freeze and report |
| Report truthfulness | Yes | Compared live report vs freeze (`gpu_execution`, `predecessors`, commits, metrics digest) |
| Failure paths and cleanup | Yes | Interrupt probes, mutant M2/M3, PS1 read for leftover processes, worktrees, overwritten evidence (fresh worktree, create-only outputs, "must not exist" guard; worktree kept on failure by design) |
| Configuration audit | Yes | New required CLI args (`--implementation-commit`, `--project-root`), PS1 parameters, PREDECESSORS and pinned CPU freeze digest classified artifact-bound/protocol-bound; no hidden default introduced; override evidence: PS1 parameter test, `seal`/`run` tests |
| Security and secrets | Yes | No `.secrets/` access; no network; binding refuses links/reparse points |
| Tests | Yes | See below |
| Docs | Partly | N063 matches the code except N1 wording; other docs not re-reviewed (PM-owned) |

## Checks run

Environment: canonical `.venv` python, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, forward-slash `PYTHONPATH` and `-o pythonpath`, `CUDA_VISIBLE_DEVICES=-1`, basetemp and TEMP/TMP under `.tmp/review-n4fix2-claude/`; import origin asserted (worktree `src`).

| Check | Command (abridged) | Result | Class |
|---|---|---|---|
| Author tests | `pytest tests/unit/test_n4_preservation.py tests/unit/test_evidence_hash_scopes.py -n 2` | 276 passed, 65 s | unit |
| Copy baseline | same file, `-k fix2`, in the committed scratch copy | 42 passed | unit |
| Mutant M1 | `n4_gpu.py` free-byte `>=` loosened by 1 GiB, whole N4 file `-x` | killed (`test_fix2_gpu_warmed_baseline_remains_strict[device]`) | mutant |
| Mutant M2 | `finish_errors` interrupt selection disabled | killed (`test_workspace_release_attempts_all_owners_double[KeyboardInterrupt-collect]`) | mutant |
| Mutant M3 | `execution_postflight` step removed in `run_gpu` | survived (213 passed) | mutant |
| Probes | binding attacks (12 cases), real bootstrap dirty-tree refusal and no-overwrite, interrupt precedence (4 scenarios), predecessor and live-report digests | as above | CPU probes |
| Live evidence | PM log, freeze and report JSON of the small run (read only; metrics file hashed, not opened) | consistent | GPU live (PM-run, not mine) |

## not_run

GPU, model load, download, provider and network use; a full run of the PS1; `nvidia-smi` by me; ruff/mypy/format (author and PM own them, no concrete suspicion); full suite (CI is canonical); other variants (base, large, giant); Linux; Hypothesis explore profile (no new grammar or parser in the delta); the author's other mutants (not replayed, per decision 111).

## Cleanup

My scratch `.tmp/review-n4fix2-claude/` (committed copy of 6bda5a3, basetemps, probes, zip) is deleted at the end of this review; no link or junction was traversed. The PM's `.tmp/worktrees/r3-n4-gpu-releasefix2` and its evidence were read only and left in place.

## Handoff labels

- **Current status:** REVIEWING complete. Verdict PASS for fix 2; no P0-P2 findings.
- **What was already done:** All five merged items checked against code, tests, mutants, probes and the live report; live numbers show warm-up reproduces the 38 MiB library residency and the strict allocator and device-free checks hold to the byte after a 106 MB peak; binding and predecessor digests verified.
- **What the next agent must do:** PM triages N1-N9 (all non-blocking; suggest folding N2 and N4 into the PM acceptance note, N5 as an optional test), reads the Sol review in parallel, then accepts the small-variant result as `diagnostics_only` evidence and decides whether the other variants are authorized. Archive the cited reports and remove the integrated worktrees under `.tmp/pm-archive/`, noting N6 before doing so.
- **What must not be repeated:** Do not rerun the small variant, the author's mutants or the full suite for these bytes; do not regenerate the CPU freeze or reuse the failed attempts; do not widen the device-free baseline after model load.
