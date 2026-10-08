# R3-E3 fix 10 independent Claude review (Sonnet 5.5)

**VERDICT: PASS.** No P0-P2 finding and no P3 finding. Five non-blocking notes below. Live GPU/CPU inference, numerics and VRAM were not re-run (not_run by design); the run 6 files were only read.

- Reviewer: Claude Sonnet 5.5 (`claude-sonnet-5-5`), cross-family reviewer of GPT-6.1 Sol work; agent review under user delegation.
- Reviewed: commit `18adb66` against parent `8fcce17`, worktree `.tmp/worktrees/r3-a2-digest-v2`, branch `r3-a2-digest-v2-20261007`. Delta only; the fix-9 reviews were read, their checks not repeated.
- No source edit, commit, push, GPU/model/provider/network call or `.secrets` access. `runs/` was only read. The only tracked-tree change is this report.

## Findings

None. Each fix-9 P3 is closed as a class (see the table), and the new `tasks/evidence/r3-e3-fix9-corrected-source-hashes.json` is a truthful additive correction.

## Per-item verification

| Item | Evidence | Result |
|---|---|---|
| F1 override test is real | `test_live_variant_request_failure_reaps_and_preserves_evidence` now does `monkeypatch.setenv("TORCH_ALLOW_TF32_CUBLAS_OVERRIDE", "1")`; reference cases assert absence in `kwargs["env"]`, the non-reference case asserts `== "1"` (control). `environment()` copies `os.environ`, so the test is non-vacuous. | Closed (recording of the override by the child is not added; the fix-9 review marked that optional) |
| F2 reference precision evidence at the GPU call site | Success case with `reference=True` asserts `precision.json` bytes and `result["precision"]` equal the exact three-boolean record, for TF32 false and true. Child test refuses each ineffective setter (matmul, cuDNN) before composition and writes no `child-environment.json`. | Closed |
| F3 Gemma arm pairing | Titled double returns 0.10, baseline 0.75, reference 0.50; the test asserts the exact baseline row objects passed to `bootstrap_ranking` and drift 0.25 across 16 combinations. | Closed |
| F4 TF32 identity | One `reference_precision_name` helper feeds schema key, directory (`run_variant`), result key (from the verified readback) and drift key; CUDA plus TF32 adds `-tf32`, CPU and CUDA-false names are unchanged. New test refuses a returned policy that disagrees with the configuration, both directions. | Closed |
| Two error codes outside the allowlist | `managed_embedding_close_timeout` and `managed_embedding_modality_unsupported` added; an AST inventory test over `managed_embeddings.py` and the literal codes passed to `_error_response`/`_send_error` in `embedding_server.py` asserts the public set is a subset and the internal `managed_embedding_invalid_response` is excluded. I checked the argument indexes against the real signatures (`_error_response(status, code, message)`, `_send_error(send, status, code, request_id)`). Hostile/arbitrary code tests are unchanged. | Closed |
| Stale test hash | New inventory JSON: I recomputed SHA-256 of all six files at `7bf7d52` and at `8fcce17`; all six match `committed_sha256`, and the saved `.tmp/e3fix9/reports/accepted-source-hashes.json` matches `historical_saved_sha256` (only `tests/unit/test_embedding_comparison.py` differs: saved `e365c147...`, committed `d74cca45...`). The inventory states its scope (Git blobs at the accepted fix-9 commit, not Fix 10 bytes, no run rebinding) and the old manifest and run files are untouched. | Truthful, additive |
| Measurement semantics | Script and schema diff is: two allowlist strings, the shared name helper, and the verified-readback result key. Drift formula, arm order, cooldown order, thresholds, dtype and TF32 selection are unchanged. | No change beyond scope |

## Run 6 report check (every number against the run files)

I parsed all tables in `tasks/R3_E3_EMBEDDING_COMPARISON_REPORT.md` and compared each cell with the run JSON by exact string of the float: 348 cells, 0 mismatches. Spot checks of the kinds requested:

- Quality: Gemma reference fp32 canonical recall@1 0.8958333333333334 and MRR 0.9224217261326636; Qwen current prose nDCG@10 0.9040015042988778.
- Separation: Gemma baseline prose AUC 0.9710286458333334, d-prime 3.018141967636318, fitted threshold 0.757090941862372; Qwen candidate canonical `stable: true`.
- Paired and drift: canonical recall@1 mean -0.05688802083333334, p05 -0.08854166666666674; prose MRR p95 -0.05345693506639002; drift canonical 0.0031739258606944265, prose 0.0028856383734821023.
- Latency: reference fp32 concurrent/8 p95 10.950657764822244 (the outlier, quoted as is); single groups have 6 samples, concurrent 12 (checked for all 5 variants).
- Memory: reference peak allocated 1966717952 and reserved 1975517184 bytes, sampled board 2038 MiB; Gemma baseline first embedding 30.041961900424212 s.
- Closure and lifecycle: all five variants have `exit_code 0`, `forced false`, `descendants_remaining 0`, `processes_closed`, `port_free`, `vram_returned` true and `sampler_errors []`; child lifecycle closed with 0 active, 0 queue, 0 workers, 0 rejected, `max_observed_batch_requests 2`, `max_observed_batch_inputs 32`; `baseline.json`/`after.json` used 0 MiB with no compute process.
- Provenance: source commit `8fcce1783831ffe467a6b498ae1534fa49b045b7`, runner SHA-256 `73cf610a...` (equals the blob at both `7bf7d52` and `8fcce17`), manifest 48 records, 296 queries and dataset SHA, board 8151 MiB driver 616.92, torch 2.14.0+cu130, transformers 5.17.0 (Qwen) and 5.19.0 (Gemma), four cooldown start/end pairs of 300.0 s, configuration passes 2, bootstrap 2000, batch 8, concurrency 2.
- Failed confirmation: all 10 variant-by-form rows record `fit.status: weak_separation` and `calibration.confirmation_passed: false` (also `max_repeat_cosine_drift: 0.0` in all 10 summaries); the report's statement that thresholds failed confirmation and must not be deployed is supported. Reference TF32 fields (requested, matmul, cuDNN) are all false in `precision.json`, `child-environment.json` and `result.json`; the other four environments record matmul false, cuDNN true, requested null.
- Result classes `gpu_live`, `performance`, `quality_review` equal `result.json.classes`; `text_to_image` not_run and `default_switch: user decision only` are quoted correctly; warm-pool latency, RAM return, Linux/H200, multi-GPU and real-corpus transfer are listed as not qualified; the default switch is stated as the user's decision. No overclaim found: the report explicitly keeps same-agent author bias, the configured-dtype/SDPA limit and the lazy first-request caveat.

## Mutants (3, own, focused tests, `-n 0`, runner swapped through `E3_RUNNER_PATH`)

| Mutant | Change | Result |
|---|---|---|
| MA | result key takes TF32 from constant `False` instead of the verified readback | Killed: `test_reference_variant_schedule_and_result_keys[True-float32-cuda-True]` raises `served precision mismatch` |
| MB | drift pairs the titled arm (`gemma_keys[-1]`) with the reference, bootstrap pairing left intact (narrower than the author's M3) | Killed: `assert 0.4 == 0.25` in the schedule test |
| MC | drop `managed_embedding_modality_unsupported` from the allowlist (author's M6 dropped the other code) | Killed: persisted code becomes `unrecognized_service_error` in the `[400-managed_embedding_modality_unsupported]` case |

## Coverage

| Dimension | How checked | Result |
|---|---|---|
| F1-F4 closure and sibling forms | Test and script diff read in full; both ineffective-setter backends, TF32 false/true, cuda/cpu, float32/bfloat16 matrix | PASS |
| Tests fail on the claimed defect | 3 mutants (MA, MB, MC) | PASS, all killed |
| Measurement semantics | Script and schema diff, drift/key/cooldown code path | PASS |
| Config audit | Author table vs diff literals; schema fields unchanged; `-tf32` and the two codes classified protocol-bound; no new setting, default or hidden literal | PASS |
| Evidence binding and honesty | Inventory JSON recomputed from Git blobs at two commits; old manifest preserved; report states Fix 10 bytes differ from the run's measured bytes | PASS |
| Report numbers | 348 cells programmatically, plus closure, lifecycle, provenance, configuration and result.json fields | PASS, 0 mismatches |
| Result classes, not_run, user-owned default | Report sections "Remaining limits and decision", `result.json` | PASS |
| Docs (N060, index, implementation-notes) | Diff read; N060 statements checked against the same run files | PASS (see note 4) |
| Lifecycle and cleanup | No process, GPU or server started by the delta; my scratch removed | PASS (see note 3 for the author's scratch) |
| Security and secrets | No `.secrets` access; error projection is still an exact allowlist; hostile-code tests unchanged | PASS |

## Non-blocking notes

1. Sibling environment override: `NVIDIA_TF32_OVERRIDE` is a documented NVIDIA runtime variable that can force TF32 off regardless of framework flags. The parent only removes `TORCH_ALLOW_TF32_CUBLAS_OVERRIDE`. It cannot change the default reference (`allow_tf32: false`), but with `allow_tf32: true` an inherited `NVIDIA_TF32_OVERRIDE=0` could make a `-tf32` labelled run not use TF32 while the Python readback says true. Reasoned, not reproduced (no GPU); excluding the variable beside the existing pop would close it.
2. The ineffective-setter tests cover a backend that refuses to turn TF32 off; the mirror case (setter ignores `True`) is not tested, though the check `value is not allow_tf32` is symmetric.
3. The author left `.tmp/e3p3` (basetemp, mutants, project-tmp, reports; 462 protected-name fixture roots, as its handoff states) in the worktree; the PM should remove it at integration per the temp-file rule. Not tracked, `git status` is clean.
4. `tasks/R3_E3_EMBEDDING_COMPARISON_REPORT.md` cites the run by an absolute machine path; a repo-relative `runs/r3-e3/20261008T084754.079726Z` (as N060 uses) would be portable.
5. CPU reference with `allow_tf32: true` stays accepted and has no distinct name (no TF32 compute on CPU); unchanged and documented by the author.

## Commands and results

Interpreter `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`, `-B -s`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` = `<wt>/src`, `CUDA_VISIBLE_DEVICES=-1`, `HF_HUB_OFFLINE=1`, TEMP/TMP/basetemp under `<wt>/.tmp/review-e3f10-sonnet/`. `image_correction` origin asserted: `<wt>\src\image_correction\__init__.py`.

| Check | Class | Result |
|---|---|---|
| `pytest tests/unit/test_embedding_comparison.py tests/unit/test_embedding_comparison_child.py -n 2` | unit / mock_contract | 314 passed, 1 deprecation warning, 24.87 s |
| Report-vs-run comparison script (read-only on `runs/`) | quality review | 348 cells, 0 mismatches; closure/lifecycle/provenance assertions all true |
| Git blob SHA-256 recomputation for the six inventory files at `7bf7d52` and `8fcce17` | artifact check | all match |
| MA, MB, MC focused mutant runs | unit mutants | all killed |

## not_run

GPU/CPU model inference, CUDA init, VRAM discovery and return, numeric drift reproduction, latency, Linux/CI, ruff and mypy (PM ran them: clean), the author's 840-test acceptance and six author mutants (not replayed), `test_e3_fix5/6/7`, `test_e3_tracked_inputs`, `test_evidence_hash_scopes` (untouched by the delta), full suite, any live command.

## Scratch and Git

Reviewer scratch `.tmp/review-e3f10-sonnet/` (basetemps, mutant copies, verification script) removed after this report was written, with a reparse-point check before deletion. Git: no source change; only this report is untracked.

## Handoff

- **Current status:** REVIEWING -> PASS (CPU/source and report-vs-evidence scope); no finding to fix; live acceptance and default switch not part of this slice.
- **What was already done:** delta review of `18adb66`, 314 targeted tests, 348-cell report verification, hash inventory recomputation, three mutants.
- **What the next agent must do:** PM integrates the ten listed paths; decide whether to exclude `NVIDIA_TF32_OVERRIDE` (note 1) and swap the absolute report path (note 4); remove `.tmp/e3p3`; the user decides any default embedding switch.
- **What must not be repeated:** this review's test run, mutants and report comparison on the same bytes; GPU or model work for this slice; rewriting run 6 or the saved fix-9 manifest.
