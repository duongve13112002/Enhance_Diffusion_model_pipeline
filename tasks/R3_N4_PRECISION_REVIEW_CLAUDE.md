# R3 N4 selectable precision: independent review (Claude Opus 5.5)

Agent review under user delegation (high-risk second reviewer, decision 176c). Round 1, single pass. Scope: worktree `.tmp/worktrees/r3-bounded-drift`, branch `r3-bounded-drift-20261006`, commit `d03d8a2`, delta `b395f68..d03d8a2` (21 files). The GPT-6.1 Sol reviewer reviews independently.

## Verdict

**PASS.** No P0-P2 finding. Five non-blocking notes and two documentation residuals follow, for PM triage.

## Findings (blocking)

None.

## Non-blocking notes (suspicions, test adequacy and wording; none names a concrete wrong result)

| # | Class | Location | Note | Suggested follow-up |
|---|---|---|---|---|
| N1 | Evidence completeness (ambient numerical flags) | `src/image_correction/n4_preservation.py:156-164` | Only the legacy TF32 getters are recorded. With torch 2.14 the legacy setter maps to `fp32_precision` (`matmul` becomes `ieee`/`tf32`, `cudnn.conv` becomes `none`/`tf32`; probed on CPU). `torch.backends.cuda.matmul.allow_{bf16,fp16}_reduced_precision_reduction` default to `True` and are neither configured nor recorded. They affect bf16/fp16 GEMM reductions, so a bfloat16 report does not record its full numerical context. The report claims no equivalence, so nothing in it is false. | Record `matmul.fp32_precision`, `cudnn.conv.fp32_precision` and both reduced-precision-reduction flags in the environment and warm-up evidence. A configurable setting is optional (a PM decision). |
| N2 | Identity labelling | `src/image_correction/n4_gpu.py:137-141` | `precision_output` checks substring containment only. A name that holds two labels (for example `x-base-bfloat16-y-base-float16-report.json`) passes for both (probed). The PS1 builds a fixed prefix, so this does not occur in the PM path. | Optionally require the exact PS1 prefix grammar, for example the regex `^r3p-n4-gpu-<variant>-<dtype>-variants-`. |
| N3 | Label granularity | PS1:127, `n4_gpu.py:137` | The TF32 choice is bound in the precision SHA256 but not in file or worktree labels. Two runs that differ only in TF32 have identical evidence file names in different worktrees. The handoff tells the PM to use a fresh run label, but nothing enforces it. Consumers must read `precision`. | Optionally add `-tf32` or `-ieee` to the label, or keep the documented PM rule. |
| N4 | Failure-status clarity (pre-existing) | `n4_gpu.py:397-407` | When `apply_cuda_precision` refuses (for example, no native bf16), `before` is still `None`. `measure` then raises "strict CUDA release baseline not restored", so status becomes `failed_release` even though nothing was loaded. The primary error is kept in `report.error`. The same behaviour existed for an early warm-up refusal before this delta. | Skip the baseline comparison when no baseline was taken, and report `failed` with the refusal reason. |
| N5 | Test adequacy | tests | The canonical-name and strict-bool validation has parametrized alias tests but no tracked Hypothesis property (CLAUDE.md s13 bug-class rule for validation logic). My 600-example explore-style hunt found no counterexample. | Optionally turn probe P4 into a tracked property test. |

Documentation residuals (PM fixes at integration, no attempt cost):
- `tasks/R3_BOUNDED_DRIFT_TASK.md:2516-2539`: the older "Exact PM command per variant" section is not marked superseded. Its commands now fail, because `-Dtype` is mandatory and its log and worktree names lack the dtype. Mark it historical and point to the 2653 section.
- `tasks/R3_BOUNDED_DRIFT_TASK.md:2578,2698`: "HEAD remains b395f68" is stale now that `d03d8a2` exists.

## Coverage table

| Dimension | What was checked | How | Result |
|---|---|---|---|
| dtype trace: config and override to `from_pretrained` and `model.to` | Profile `dtype`, then `select_precision` (full strict revalidation), then `LocalMetrics.tensor_dtype`, then `from_pretrained(dtype=...)` and `model.to(device, dtype)` | Code read `n4_preservation.py:121-131,728-759`; `test_n4prec_loader_exact_dtype_and_tf32` (all 3 dtypes x TF32) | OK |
| Warm-up ops and input tensors (mixed dtype) | Warm-up tensors all use the selected dtype. Inference pixels go uint8 to selected dtype, and mean/std are in the selected dtype. Output goes to CPU float32. MS-SSIM stays CPU float32. In Transformers 5.17, DINOv2 casts to the patch-embed weight dtype and interpolates in float32, then casts back. | Code read `n4_preservation.py:663-684,778-792`; installed Transformers DINOv2 source | No silent upcast or mixed-dtype error path found |
| bf16 native probe | `is_bf16_supported(including_emulation=False)` returns before `_check_bf16_tensor_supported`, so it makes no allocation that would break the zero-allocator warm-up precondition | Raw torch 2.14 source (`inspect.getsource`) | OK |
| TF32 in the model-running child before load, with readback | `run_gpu` and `LocalMetrics` capture the prior flags, set both flags with readback before warm-up and load, and restore them in `finally` and `close` (including the constructor-failure path) | Code read; real legacy setter/getter probe on torch 2.14 (CPU, no CUDA init); M1 mutant | OK (N1 notes ambient flags) |
| Resource admission per dtype | 16-bit reserve = full F32 file; float32 doubles weights and workspace. Giant float32 needs 13,386,978,160 B and is refused at 8 GiB minus 600 MiB, before `run_pilot` and model load. Small, base and large are admitted in all 3 dtypes. | Probe P1 against committed manifests and resources JSON; M2 mutant | OK |
| Absent-override rule | With no override, a profile and resource dtype mismatch refuses. An explicit override must equal the selected dtype. The PS1 always passes `--dtype`. | Code read `n4_gpu.py:56-73`; M3 mutant | OK |
| Precision in the seal and evidence identity | `precision` (dtype, TF32, SHA256) and `variant_label` are sealed. Run, pilot and verifier compare them. v3 is required, so a v2 seal is refused. Reusing a sealed binding with another dtype or TF32 is refused before load. | Code read; `test_n4prec_rehashed_precision_mismatch_before_load`, `test_n4prec_postrun_verifier_precision` (in suite); probe P4 (6 distinct identities) | OK |
| Float16 historical evidence safety | New names `r3p-n4-gpu-<v>-<dtype>-variants-*` and worktrees ending `-<v>-<dtype>` cannot equal the historical `r3p-n4-gpu-<v>-variants-*` or `r3-n4-gpu-variants-<v>`. All writes are create-only (`open("x")`, `CreateNew`, `Test-Path` refusal). A v3 run cannot reuse a v2 freeze. | Code read PS1:76-87,127-131, `n4_gpu.py:128-134,231-233` | OK (N2, N3 notes) |
| Canonical names, aliases, case, absent field | `Precision` is a Literal in a strict schema; `allow_tf32` is required and strict-bool; CLI `choices`; PS1 `ValidateSet` plus case-sensitive `-cin` | Probe P1 (`BFLOAT16`, `bf16`, `half`, `float64`, `torch.bfloat16`, leading space; `"true"`, 1, 0); Hypothesis hunt P4 (600 examples incl. Unicode lookalikes, zero-width); suite tests | OK |
| Seal compatibility with the real CPU primary profile | The `.tmp` primary profile lacks `allow_tf32`; `allow_tf32` is in `COMPUTE_FIELDS`, so the seal comparison is equal for all 4 GPU profiles | Probe P1 against `.tmp/calibration/r3p-n4-cpu-profile-20261008.json` | OK, no seal refusal at GPU time |
| Isolated-launch blob coverage | `ADMISSION_FILES` covers the launcher, entry, bootstrap, `n4_binding.py` and the PS1. `execution_binding` hashes the full committed `src/image_correction`, `scripts` and `configs` trees and requires them clean, so every changed runtime and config file is covered. | Code read `n4_isolated_launch.py:22-65`, `n4_binding.py:78-147` | OK |
| PM command | One variant and one dtype per invocation; the worktree suffix and log name must carry both; create-only log; seal and run get identical precision arguments; post-exit `nvidia-smi` gate and verifier unchanged and run after Python exits; the documented example satisfies the name checks | Code read PS1; Windows PS1 tests in suite | OK (doc residual) |
| Configuration audit | 16 rows; each configurable row has a named override or failure test; literal classes assigned; GPU profiles and resources declare bfloat16/false; CPU float32/false | Read task file 2630-2651; config-audit skill checklist | Complete |
| Lifecycle and cleanup | TF32 restore owners in warm-up, `LocalMetrics.close` and `run_gpu`; allocator and device-free gates unchanged | Code read | OK |
| Security and secrets | No credential path touched; paths project-contained; `.secrets/` never opened | Code read | OK |
| Docs | N065 matches the code (override rule, admission arithmetic, v3, warm-up v1 rationale); index updated | Read N065 | OK (2 task-file residuals) |
| Pre-mortem N4 items (1.3, 2.3/2.4, 5.2; 6.1 pre-existing) | Dispositions match the code | Read the catalogue's N4 items only | OK |

## Checks run (label: unit / mock_contract unless stated)

Environment: canonical `.venv` python, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` set to the worktree `src`, TEMP/basetemp under `.tmp/review-n4prec-claude/`, `CUDA_VISIBLE_DEVICES=''` for probes. Import origin asserted to be the worktree `src/image_correction/__init__.py`.

| Check | Command | Result |
|---|---|---|
| Targeted suite | `python -B -m pytest tests/unit/test_n4_preservation.py tests/unit/test_evidence_hash_scopes.py -q -n 2 -p no:cacheprovider` | **404 passed** in 69.5 s (`test_n4_*.py` = only `test_n4_preservation.py`) |
| P1 probe | seal comparison vs real CPU primary profile; admission per variant x dtype; alias and strict-bool refusals; label ambiguity | as tabulated above |
| P2 probe | torch 2.14 legacy TF32 setter/getter and `fp32_precision` mapping (CPU, no CUDA init) | readback consistent; `none` and `ieee` mapping noted (N1) |
| P3 probe | `is_bf16_supported` source | no allocation with `including_emulation=False` |
| P4 probe | Hypothesis hunt, 600 examples, `select_precision` and `precision_binding` | no counterexample; 6 distinct identities |
| Mutant M1 | delete `apply_cuda_precision` in `LocalMetrics.__init__` | **killed** by `test_n4prec_loader_exact_dtype_and_tf32` (6/6 params) |
| Mutant M2 | admission workspace not dtype-scaled | **killed** by `test_n4prec_explicit_overrides_and_resource_arithmetic[*-float32]`, `test_n4prec_all_variant_admission[float32-*]` |
| Mutant M3 | absent-override profile and resource dtype mismatch allowed | **killed** by `test_n4prec_explicit_overrides_and_resource_arithmetic` (4 params) |
| Mutant baseline | unmutated copied source, same selectors | 12, 84 and 79 passed |

Mutants ran on copied-source trees (origin asserted), not in place, so the parallel reviewer's worktree was never modified.

## not_run

- GPU, model load, download, provider and network calls: excluded by the assignment (an E3 GPU run is active). bf16 and fp32 CUDA kernel behaviour, actual VRAM fit, peak and release, the post-exit `nvidia-smi` gate and quality or equivalence remain PM live checks.
- Ruff, mypy and flake8: not rerun (author ran them once; no concrete suspicion; decision 111).
- Full suite and the author's mutant replays: not rerun (decision 111/110).
- Linux and CI: not available here.

## Handoff

- **Current status:** REVIEWING. This review is PASS with no blocking finding; it awaits the Sol review and PM triage.
- **What was already done:** a single-pass review of every dimension on `d03d8a2`; 404 targeted tests passed; 4 probes; 3 reviewer mutants, all killed; reviewer scratch deleted.
- **What the next agent must do:** the PM merges this with the Sol review. Optionally adopt N1-N5. Fix the two task-file wording residuals at integration. Then run one variant and one dtype per invocation with the documented PS1 command, and check `environment` and `warmup` TF32 readback, `precision`, `resource_admission.dtype`, the strict release and the post-exit gate.
- **What must not be repeated:** do not rerun this targeted suite or these mutants on the same bytes; do not relabel the historical float16 evidence; do not run GPU commands before the reviewed commit.

Lessons learned: none new.
