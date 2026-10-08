# R3-E3 fix 9 independent Claude review

**VERDICT: PASS.** No P0-P2 finding. Four P3 findings (three test-adequacy gaps proven by surviving mutants, one label gap on a non-default setting) and non-blocking notes below. Live GPU/CPU inference, numerics, VRAM headroom and return remain not_run.

- Reviewer: Claude Opus 5.5 (`claude-opus-5-5`), second high-risk reviewer (user decision 176c); agent review under user delegation.
- Reviewed: commit `7bf7d52`, delta `00eb3c5..7bf7d52`, worktree `.tmp/worktrees/r3-a2-digest-v2`, branch `r3-a2-digest-v2-20261007` (HEAD `01e3da7` adds only the Sol review). Sol review read first; its checks were not repeated.
- No tracked edit, commit, push, GPU/model/provider/network call or `.secrets` access. The only tracked-tree change is this report.

## Precision trace (reference block to forward pass)

`r3-e3.example.yaml` reference (enabled/cuda/float32/false) -> `measure_variants` (`scripts/r3_e3_compare_embeddings.py:1530`) calls `run_variant(cpu=False, reference=True)` after cooldown 4 -> `overlay` sets `knowledge.embedding.dtype=float32`, keeps the 3 GiB budget and host lease (`:1079-1090`) -> child launched with `--allow-tf32 false`, `TORCH_ALLOW_TF32_CUBLAS_OVERRIDE` popped (`:1264-1267`) -> `_child` sets both legacy flags and reads them back before `compose_managed_embedding_service` (`:958-977`) -> Gemma `_load` passes `dtype=torch.float32` to `from_pretrained` (`embedding_gemma2_backend.py:196,233`); inference runs in the same process on a `ThreadPoolExecutor` thread under `inference_mode` with no autocast (`:321,353,412`); TF32 flags are process-global, so threads inherit them. No subprocess is created by the service. Installed transformers sets TF32 only from `TrainingArguments` (`transformers/utils/import_utils.py:735`, callers only in `training_args.py`); the embedding_gemma2 modeling code has no autocast or TF32 call.

Real torch 2.14.0+cu130 probe (CUDA hidden, flags only): defaults matmul False / cuDNN True; after the child policy both False, `cuda.matmul.fp32_precision=ieee`, cuDNN conv/rnn `none` (non-TF32). Float32 admission: 877,520,944 x 2 = 1,755,041,888 bytes <= 3,221,225,472 budget; the budget is an admission check, not a runtime cap, so the 8 GB board is not artificially limited.

## Findings

### F1 (P3, reproduced): forced-TF32 override exclusion has no effective test, and the child readback cannot detect it

- **Class:** evidence gate whose only enforcement is untested (environment-borne precision override). File: `scripts/r3_e3_compare_embeddings.py:1267`; test `tests/unit/test_embedding_comparison.py:772`.
- **Steps:** (1) probe `tf32_policy(torch, False)` with real torch under `TORCH_ALLOW_TF32_CUBLAS_OVERRIDE=1`: readback still reports `cuda_matmul_allow_tf32: False`; the string is still present in `torch_cpu.dll` of `.venv-embedding-gemma2` (offset 258830840), so the override is still consulted by the runtime outside the Python getter. (2) Mutant MB deletes the `env.pop(...)` line; run `pytest tests/unit/test_embedding_comparison.py -k "test_live_variant_request_failure_reaps_and_preserves_evidence and True"` with `E3_RUNNER_PATH` on the mutant.
- **Observed:** 18 passed (mutant survives): the test never sets the variable in `os.environ`, so `not in kwargs["env"]` is vacuous.
- **Expected:** a regression that sets the variable and fails when it reaches the reference child.
- **Why it matters:** if the pop regresses, a live reference could compute matmuls with TF32 while precision.json reports both flags false; nothing in the parent or child would notice. Current code is correct.
- **Minimal fix:** `monkeypatch.setenv("TORCH_ALLOW_TF32_CUBLAS_OVERRIDE", "1")` in that case; optionally the child also refuses (fixed message) when the variable is present under an explicit policy and records its absence in `precision.tf32`.

### F2 (P3, reproduced): the GPU reference's parent precision gate is not covered at its call site

- **Class:** evidence binding gate bypass at the default path. File: `scripts/r3_e3_compare_embeddings.py:1341`.
- **Steps:** mutant MC changes `if reference or cpu:` to `if cpu:` (GPU reference skips `reference_precision_evidence`); run the reference lifecycle cases plus `test_reference_variant_schedule_and_result_keys`.
- **Observed:** 21 passed. Sol's R2 mutated the function body; no test asserts that the default CUDA reference result actually carries the verified `tf32` record.
- **Expected:** the success lifecycle case with `reference=True` asserts `precision.json` (and the returned `precision`) contain the three TF32 fields from the child.
- **Why it matters:** decision 178a's central gate (TF32 disabled, verified before the first request) could be dropped for the default GPU reference with a green suite. Current code is correct.
- **Minimal fix:** in the `success` reference case assert `json.loads((directory/"precision.json").read_bytes())["tf32"] == {...False...}`.

### F3 (P3, reproduced): drift arm pairing is untested

- **Class:** paired-metric binding. File: `scripts/r3_e3_compare_embeddings.py:1575` (`baseline = results[gemma_keys[0]]`).
- **Steps:** mutant MA uses `gemma_keys[-1]` (the titled arm, a different Document prompt) against the baseline-arm reference; run `test_reference_variant_schedule_and_result_keys`.
- **Observed:** 3 passed: the double returns identical scores for both Gemma arms.
- **Expected:** a failing test, since drift must compare the same arm/prompt at two precisions.
- **Why it matters:** a regression would publish a prompt difference as precision drift under the key `gemma-bfloat16-vs-cuda-float32-max-cosine-drift`. Current code is correct (the schema forces `[baseline, titled]`).
- **Minimal fix:** give the titled-arm double different scores and keep the expected drift at 0.25.

### F4 (P3, reasoned): a TF32-enabled CUDA reference carries the float32 reference labels

- **Class:** precision relabel (sibling of device/dtype relabel). Files: `src/image_correction/embedding_comparison.py:83`, `scripts/r3_e3_compare_embeddings.py:1139,1584`.
- **Path:** `reference.allow_tf32: true`, device cuda -> directory `...-reference-cuda-float32`, result key `gemma-reference-cuda-float32`, drift key `gemma-bfloat16-vs-cuda-float32-max-cosine-drift`; none names TF32. precision.json and result.json `variants` do record `requested_allow_tf32: true`, so evidence is not hidden.
- **Expected:** names that cannot be confused with the decision-178a reference (TF32 disabled).
- **Minimal fix:** append `-tf32` to result key, directory and drift key when `device == "cuda" and allow_tf32`; optionally refuse `cpu` with `allow_tf32: true` (meaningless on CPU; currently accepted and recorded as requested).

## Non-blocking notes

- SDPA memory-efficient attention for float32 on Sm80+ uses CUTLASS `OpMultiplyAddFastF32` (3xTF32 emulation, near-fp32 accuracy) regardless of the TF32 flags (`torch/include/ATen/native/transformers/cuda/mem_eff_attention/gemm_kernel_utils.h:143`, Gemma venv). The reference is therefore "fp32-accurate", not strictly IEEE in attention; the selected SDPA backend is not recorded. Selecting `eager` or `math` for the reference, or recording the backend, would make the claim exact.
- "Served dtype" in service-info and child evidence is the configured `settings.dtype`, not an observation of loaded parameter dtypes; the live command's "actual served dtype" overstates it. Recording `next(model.parameters()).dtype` after load would close this.
- `SAFE_SERVICE_ERROR_CODES` omits two codes the server can emit (`managed_embedding_close_timeout`, `managed_embedding_modality_unsupported`, `managed_embeddings.py:298,388,813`); they fail closed to `unrecognized_service_error`. Backend load and inference codes collapse to listed codes, so the run-5 class is covered.
- `docs/note/N060-embeddinggemma2-integration.md:245` still names a CPU float32 reference; PM docs-at-acceptance.
- Sol's P3 (stale saved test-file hash) not re-examined.

## Coverage

| Dimension | How checked | Result |
|---|---|---|
| Float32 + TF32 in the model process | Source trace above; real-torch flag probe; transformers TF32 grep; process/thread grep of `src/` | PASS |
| Evidence from real state | Readback after set; override probe (F1) | PASS; F1 |
| Float32 admission on 8 GB | `_admit_resources`, `_max_memory`, profile budgets | PASS; headroom live-unqualified |
| Cooldown/lease/closure order | `measure_variants`, `run_variant` gates, schedule test | PASS |
| No relabel of CPU/bf16/TF32 | Name/key derivation, served-identity check, `result_key` equality | PASS for device/dtype; F4 for TF32 |
| Validation edges | Schema read; absent block, legacy key, aliases, float16, strict bools covered by tests; cpu+TF32 true | PASS; F4 note |
| Disabled reference | Drift `not_run`, no absent lookup | PASS |
| HTTP evidence leakage | `http_failure_evidence`, `failure_reason`, server error envelope and emitted codes | PASS; allowlist note |
| Fix-8 lifecycle regressions | Preflight scope split, reaper/scratch retention path in changed `run_variant` | PASS |
| Tests adequacy | 3 reviewer mutants | 3 survived -> F1-F3 |
| Config audit | Author table vs diff literals | PASS; no unclassified literal |
| Docs / live command | Task section 1641+, example, N060 | PASS; N060 residual |
| Security / secrets / paths | Offline env, no `.secrets` access, contained scratch | PASS |

## Commands and results

Interpreter `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`, `-B -s`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` = `<worktree>/src`, `CUDA_VISIBLE_DEVICES=-1`, HF offline, TEMP/basetemp/cache/Hypothesis under `<worktree>/.tmp/review-e3fix9-claude/`. Origin asserted before the run (`origin ok ...\r3-a2-digest-v2\src`) and by each test module's collection assertion.

| Check | Class | Result |
|---|---|---|
| `pytest tests/unit/test_embedding_comparison.py test_embedding_comparison_child.py test_e3_fix5.py test_e3_fix6.py test_e3_fix7.py test_e3_tracked_inputs.py test_evidence_hash_scopes.py -n 2` | unit / mock_contract | 692 passed, 1 deprecation warning, 58.4 s |
| TF32 flag semantics probe, real torch 2.14 | unit probe | as stated in the trace |
| Override readback probe | unit probe | readback False under override=1 (F1) |
| MA drift arm | mutant | survived, 3 passed (F3) |
| MB override pop | mutant | survived, 18 passed (F1) |
| MC GPU gate call site | mutant | survived, 21 passed (F2) |

An initial run with a reviewer plugin on `PYTHONPATH` errored at collection (the tests derive the expected origin from `PYTHONPATH`); it is not evidence and was rerun as above.

## not_run

GPU/CPU inference, CUDA init, VRAM discovery and return, numerical drift, latency, Linux/CI, ruff/mypy (no syntax/type suspicion), full suite, Sol's probes and author mutants (not replayed), live command.

## Scratch and Git

Reviewer scratch `.tmp/review-e3fix9-claude/` (probes, mutant copies, basetemps; 12,667,702 bytes) was checked for containment and had no reparse points before it was removed in full. It included 426 test-created fixture directories named `.secrets`/`models`/`.venv`/`runs` inside the pytest basetemp (dummy test data, not project trees). Their contents were never listed or opened. Nothing remains. Git: HEAD `01e3da7`, no tracked diff; only this report is untracked.

## Configuration audit (reviewer check)

Every changed value has a row in the author's audit (task file, fix-9 section): `reference.enabled/device/dtype/allow_tf32` configurable with required strict validation and non-default tests; CPU VRAM 0, gpu_sharing None, override pop and readback gates safety-bound; HTTP code set, unknown sentinel and 4096-byte bound protocol/safety-bound; names protocol-bound. No hidden material default or unclassified literal found. Test gaps F1-F3 weaken the rows "Forced TF32 environment override exclusion", "Reference precision evidence gates" (GPU call site) and "Actual variant/result/drift precision keys" (arm pairing).

## Handoff

- **Current status:** REVIEWING -> PASS from this reviewer (CPU/source scope); four P3s for PM triage; live acceptance not_run.
- **What was already done:** full single-pass review of the delta and its callers; 692 targeted tests passed; precision, admission, HTTP and lifecycle traces; three surviving reviewer mutants documented.
- **What the next agent must do:** PM merges with Sol's review; decide whether F1-F4 are fixed now (test-only edits for F1-F3, naming for F4) or recorded as residuals; on the live run check `precision.json` TF32 fields, absence of the override variable, and VRAM return after the fifth variant.
- **What must not be repeated:** this review's test run and mutants on the same bytes; GPU/model work in CPU review; rebinding run 5.
