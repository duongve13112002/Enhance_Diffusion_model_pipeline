> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PREC attempt 2: independent first review (Claude Opus 5.5)

- **Reviewer:** Claude Opus 5.5, high effort, agent review under user delegation (not human review). I did not write this change.
- **Candidate:** branch `r3-prec-20261008`, delta `ab4fedd..d937a46` (33 files), handoff `tasks/R3_PREC_A2_TASK.md`. Worktree clean at d937a46.
- **Environment:** canonical `.venv` Python, Torch 2.14.0+cu130 (CPU only), `-B -s -X faulthandler`, user site and bytecode writes disabled, `PYTHONPATH=<worktree>/src`, and the `image_correction` import origin asserted in every probe and mutant. No GPU, model, network or download. I did not open `.secrets/`.
- **Verdict: FAIL.** There is one P1 (F1) and one P2 (F2), both reproduced. F3 and F4 are P3 and do not block.

## Findings

### F1 (P1, reproduced): every shipped `allow_tf32: false` profile refuses every self-hosted Torch route in a fresh process

- **Bug class:** an operational prerequisite that no code, configuration or profile can satisfy, combined with tests that mask the production path. The root cause is that `torch_tf32_scope` requires an already-matching cuDNN baseline (`src/image_correction/resources.py:565-568`). A pristine Torch 2.14 process reports cuDNN conv and rnn as `tf32` (internal DEFAULT; `include/ATen/Context.h:554-555`), and nothing in `src/` ever establishes another baseline. `git grep cudnn -- src` returns only resources.py.
- **Affected configuration:** every committed profile sets `allow_tf32: false`.
  - `configs/dev.yaml`: lines 125, 513, 655, 799, 958 and 1322.
  - `configs/linux-h200.yaml`: lines 117, 272 and 463.
  - All of `configs/services/*.example.yaml` (SAM 3, the SDXL editors, embedding, knowledge and correction).
- **Affected callers:**
  - `sam3_adapter.py:147` (load) and `:283` (batch).
  - `local_editor.py:449` and `:515`.
  - `flux2_editor.py:429` and `:882`.
  - `qwen21_editor.py:536` and `:1199`.
  - `qwen_embedding_backend.py:152` and `:269`.
  - `embedding_gemma2_backend.py:210` and `:368`.
- **Steps to reproduce:** pristine process, environment overrides unset, no test fixture.
  1. Bare scope: `with torch_tf32_scope(torch, False): ...` raises `RuntimeError: Torch cuDNN baseline must already match the requested policy`. All selectors are unchanged afterwards.
  2. Managed Qwen embedding route, production shaped: CPU device, `allow_tf32=False` and float32, as in dev. The probe imports `tests.unit.test_qwen_embedding_backend` and calls `test_factory_loads_offline_and_encodes_with_official_query_shape(<dir>)` directly. That bypasses the test-only autouse `explicit_cudnn_test_baseline` fixture.
     - Observed: `QwenEmbeddingBackendError: Managed embedding backend could not be loaded.` A wrapper around the scope shows the cause is the same cuDNN refusal.
     - This happens even though the route runs on CPU, where cuDNN is never used.
  3. SAM 3, using the same method with `tests.unit.test_sam3_adapter`:
     - `test_runtime_loader_uses_verified_local_safetensors_arguments` raises a raw `RuntimeError: Torch cuDNN baseline must already match ...`.
     - `test_uncached_path_expands_pixels_and_preserves_contract_parity` raises `Sam3AdapterError: SAM 3 inference failed.`, with the cuDNN refusal as its cause.
- **Expected:** a service started from a committed profile can load and run its configured local model, as at ab4fedd.
- **Observed:** every load and compute operation refuses. The editors, SAM and embedding fail in exactly the same scope, which is shared code. The embedding and SAM error mapping turns the refusal into a generic "could not be loaded" or "inference failed", so an operator cannot see the prerequisite.
- **Why it matters:**
  - Every previously qualified local route becomes unusable on the default dev and H200 profiles. That is an operational regression of the whole self-hosted pipeline.
  - The configuration audit row "cuDNN policy: configurable (requested)" is not met: the configured default cannot be honoured, and the prerequisite exists in no configuration, profile or `configs/README.md`.
  - Tests hide it. `tests/support/precision.py:configured_cudnn` is installed as an autouse fixture in `test_qwen_embedding_backend.py:515`, `test_embedding_gemma2_backend.py:1081` and `test_sam3_adapter.py:579`. The only fresh-process "default" test (`test_r3_precision_a2.py:68`) asserts the refusal as correct behaviour.
  - The author flags this as a residual ("PM must review this operational prerequisite"), but a blocking prerequisite with no implementation is not a residual. It fails the configuration gate in CLAUDE.md section 5 (hidden platform value, untested setting).
- **Sibling sweep:** see the cuDNN admissibility table below.
  - The `true` policy is admitted in a pristine process.
  - `false` is refused in every route listed above.
  - CPU-only routes (CPU embedding) are refused as well.
  - No owned entrypoint (`sam3_worker.main`, `editor_worker.main`, the embedding and knowledge servers, `cli.main`) sets a baseline.
- **Minimal fix:** see the triage answer below. In short: an owned process establishes its cuDNN baseline once at startup from configuration, records it, and keeps the current refusal for processes the project does not own. Add tests that run a production-shaped fresh process without the autouse fixture.

### F2 (P2, reproduced): a matching cuDNN baseline set through Torch's new API is refused as "uncapturable"

- **Bug class:** state capture depends on a legacy aggregate getter that raises on valid new-API states. The root cause is that `_precision_snapshot` reads the unqualified legacy getter `backends.cudnn.allow_tf32` (`resources.py:487`, also used for evidence at `:520`).
- **Steps to reproduce:** in a pristine process, set `torch.backends.cudnn.conv.fp32_precision = "ieee"` and `torch.backends.cudnn.rnn.fp32_precision = "ieee"`. Both read back as `ieee` and the parents read `none`. Then run the managed embedding route with `allow_tf32=False`, or call `torch_tf32_scope(torch, False)` directly.
- **Observed:** `RuntimeError: Torch precision selectors cannot be captured exactly`. Its cause is Torch's legacy getter error: "cuDNN conv and cuDNN RNN have different TF32 flags ... mix of the legacy and new APIs".
- **Controls:**
  - The legacy setter `torch.backends.cudnn.allow_tf32 = False` produces conv/rnn `none`/`none` with the legacy flag false. That baseline is admitted, and the encode succeeds.
  - `allow_tf32 = True` produces `tf32`/`tf32`/True, which is also admitted.
- **Expected:** N065:31 says "An explicitly configured matching cuDNN baseline admits either policy". A conv and rnn baseline of `ieee`/`ieee` with neutral parents is exactly readable through the op-qualified getters, which `_FP32Precision` exposes at `torch/backends/__init__.py:63-78`.
- **Why it matters:**
  - Valid baselines are wrongly refused.
  - The documented admission claim is false for the API that Torch recommends.
  - A fix for F1 that uses the new API would be refused by this code.
- **Sibling sweep:**

  | Baseline | Result |
  |---|---|
  | Pristine DEFAULT | Refused for false (F1) |
  | Legacy setter, false or true | Admitted |
  | New API conv/rnn `ieee` | Refused (this finding) |
  | Split conv `tf32` / rnn `ieee` | Refused (intended) |
  | CUDA/all parent `ieee` or `tf32` | Refused by the parent guard (intended); `tf32` plus legacy false is refused through the same getter error |

- **Minimal fix:** capture and observe cuDNN only through the op-qualified selectors (conv, rnn) and the CUDA/all parent. Derive `cudnn_allow_tf32` evidence as "conv and rnn both resolve to tf32". Drop the unqualified legacy getter from the snapshot. Alternatively, state in N065 that only a legacy-setter baseline is admissible and make the F1 owned baseline use that setter.

### F3 (P3, reproduced by mutants): three stated scope guards have no killing test, including the R2-S1 class

All three reviewer mutants survived both test sets:
- `tests/unit/test_r3_precision_a2.py` plus `test_r3_precision.py`: 170 passed per mutant.
- `test_r3_precision_fix1.py` plus `test_resources.py`: 101 passed per mutant.

Each ran on a copied tree, and the import origin was verified.

| Mutant | Change | Why it survives / consequence |
|---|---|---|
| R1 | `resources.py:598,601`: exit drift checks run only for the last user | No test drifts state while two users overlap. The handoff claims non-last exits validate. A mutant non-last user reports success after compute ran on drifted precision. |
| R2 | `resources.py:556-557`: the joiner's drift comparison is disabled | `test_same_policy_admission_refuses_existing_cpu_drift` (a2:136-141) still passes. The inner `pytest.fail` (a BaseException) is replaced by the exit-time `RuntimeError` in the scope's `finally`, which satisfies `pytest.raises(RuntimeError)`. A mutant joiner runs on drifted state. |
| R3 | `resources.py:563`: only the generic parent is checked, not CUDA/all | Only the generic parent is tested (probe fixture case `parent`), although the handoff's finding-to-test table claims a "generic/CUDA parents" sweep. The mutant reproduces the R2-S1 inheritance loss: after the scope, removing the CUDA/all parent leaves `cuda.matmul` explicitly at `tf32` or `ieee` instead of `none`. In my parent probe, the original code refuses the same states before mutation. |

- **Expected:** each safety-bound guard has a test that fails when the guard is removed.
- **Why it is only P3:** the current code is correct. These are gaps in the tests and in a handoff claim, and they leave the attempt's central invariant without regression protection.
- **Minimal fix:**
  - (a) A two-user test (thread or nested) that drifts a selector while both users are active, then asserts the non-last exit raises and the last exit restores.
  - (b) Rewrite the joiner test so the inner body sets a flag instead of calling `pytest.fail`, then assert the flag stayed unset.
  - (c) Add a `cuda_all` parent case (`torch.backends.cudnn.fp32_precision = "tf32"` or `"ieee"`) to `precision_selector_probe.py` and to `test_uncapturable_baseline_refuses_before_mutation`.

### F4 (P3, reasoned; documentation, fixable by the PM)

- `configs/README.md:359-361` still says "both CUDA matmul and cuDNN are applied/read back ... then restored". The code now never writes cuDNN and refuses a mismatch.
- N065:31 overstates admission (see F2) and gives no operator procedure for the false policy (see F1).

## Triage answer: does the read-only cuDNN design refuse every local route by default?

**Yes. This is a P1 operational regression, reproduced on CPU.**

### Evidence

- **Torch source** (`.venv/Lib/site-packages/torch`, 2.14.0+cu130; read only):
  - `include/ATen/Context.h:49-54`: DEFAULT is an internal sentinel, distinct from NONE.
  - `include/ATen/Context.h:504` and `:547-560`: `allow_tf32_cudnn = true`; CUDA conv and rnn start at DEFAULT; CUDA matmul starts at NONE (or TF32 under `TORCH_ALLOW_TF32_CUBLAS_OVERRIDE`).
  - `backends/cudnn/__init__.py:236-242`: the legacy `allow_tf32` property and the `cuda/all` `fp32_precision` property.
  - `backends/cudnn/rnn.py:121-125` and `backends/__init__.py:63-78`: the op selectors.
- **Pristine readback:** cuDNN conv and rnn read `tf32`, the legacy flag reads True, and every parent reads `none`. With `False`, the scope refuses before any mutation. `True` is admitted and restored exactly.
- **Routes:** every caller listed in F1 uses the same scope. Every committed profile and service example sets false. No production code establishes a baseline. The SAM and embedding route probes confirm the refusal end to end through labelled doubles.

### Design that keeps the exact-restore invariant

1. **Owned-process baseline.** The project's own worker and service entrypoints establish the cuDNN baseline once, at process start, before the first scope or model import. These are `sam3_worker.main`, `editor_worker.main`, the embedding and knowledge server startup, and `cli.main` when it hosts in-process local routes.
   - Use a new helper such as `establish_owned_cudnn_baseline(torch, allow_tf32)`.
   - **Setter:** use the legacy setter `torch.backends.cudnn.allow_tf32 = allow_tf32`, which probes show gives a consistent, capturable `none/none/False` or `tf32/tf32/True` state. Use the new op selectors only after F2 is fixed.
   - **Readback:** read the selectors back and refuse on a mismatch.
   - **Ownership record:** record a process-level owner `(torch, policy)`.
   - **Refusals:** refuse if a scope has already run, or if the process is later asked for the other policy (one Torch process, one policy).
   - **No restore:** never restore this baseline. Its lifetime is the process lifetime, and DEFAULT is never captured or needed.
   - **Scopes unchanged:** scopes keep capturing and restoring only `cuda.matmul.fp32_precision` against this explicit baseline, so the stated invariant holds unchanged.
2. **Evidence.** Bind how the cuDNN state was established (for example an owned-start marker in the service info, structured logs and provenance), so a reader can tell an owned baseline from an ambient one. This changes the evidence allowlist and stale-hash scopes, so it must be enumerated.
3. **Processes the project does not own.** In-process library use without that entrypoint call keeps today's refusal, but with a precise, stable code (for example `unsupported_precision_baseline`). SAM and embedding error mapping must surface it instead of "could not be loaded" or "inference failed".
4. **Rejected alternative.** Writing cuDNN inside the scope is not sound: no public setter accepts DEFAULT (the author's experiment, consistent with the `Context.h` enum comment), so the A1 behaviour would return.
5. **Tests.**
   - Fresh-process, production-shaped tests through the real entrypoint helper, using the dev and H200 values and both policies.
   - A second-policy refusal in the same process.
   - An unowned-process refusal.
   - Remove the autouse baselines, or keep them only where a test explicitly simulates an owned process.

### Related non-blocking risk for the true policy

Writing only the new CUDA matmul selector leaves the legacy matmul mode at HIGHEST. Inside a `true` scope, `torch.get_float32_matmul_precision()` and `torch.backends.cuda.matmul.allow_tf32` therefore raise.
- **Reproduced on CPU:** tiny CPU matmul, linear, conv2d, LSTM and SDPA run fine inside the scope; only the legacy getters raise.
- **Inside false scopes:** the same mixed state also occurs when the baseline came from `set_float32_matmul_precision("high")` or `("medium")`.
- **GPU, unverified:** `torch_cuda.dll` imports `Context::allowTF32CuBLAS`, which carries this consistency check. Whether a CUDA kernel path calls it cannot be shown on CPU.
- **Requirement:** GPU qualification of `allow_tf32: true` must execute fp32 CUDA matmul (cuBLAS and cuBLASLt) and SDPA inside the scope before true is advertised.
- **Other callers:** transformers, diffusers and accelerate only call the setters; torch inductor reads the getter, but the project does not use `torch.compile`.

## Coverage table

| Dimension | Checked | How | Result |
|---|---|---|---|
| Research evidence table | Yes | Read the A2 task, then rechecked against installed Torch source: `Context.h:49-60, 380-400, 495-560`; `backends/__init__.py:35-125`; `cudnn/__init__.py:225-250`; `cudnn/rnn.py:121-127`; `cuda/__init__.py:150-215`; `mkldnn/__init__.py:106-130` | Present. Claims match the source, except the N065 admission claim (F2). |
| Correctness, capture and restore | Yes | Line-by-line review of `resources.py:463-609`; fresh-process probes (pristine false/true, legacy false/true, new-API cuDNN, broad `high`, `cudnn.flags()` context, CUDA/all parent) | Restoration is exact for every admitted baseline I probed. F1, F2. |
| Edge and failure paths | Yes | Code trace of admission rollback (`except BaseException`), exit `finally` ordering, restore readback, foreign drift | Correct. Note N2. |
| Concurrency, nested and overlapping | Yes | Code trace; mutants R1 and R2 | Logic is correct; the tests do not protect it (F3). |
| Security and secrets | Yes | Diff scan; no credential handling; `.secrets/` never touched | Clean. |
| Evidence binding (closed allowlist) | Yes | `validate_tf32_evidence` with `StrictBool` model fields (`editor_contracts.py:735-742`, `sam3_contracts.py:201-207`); the A2 property test passed under the explore profile | Clean: exact five-key equality, no coercion. Note N6. |
| Stale hash scopes | Yes | Read `reports/stale-scopes.json`; ran `tests/unit/test_evidence_hash_scopes.py` | 64 passed. The stale set is enumerated; no pins edited. |
| Configuration audit | Yes | Audit rows checked against the profiles, `configs/README.md` and the callers | The cuDNN row fails (F1); README is stale (F4). Other rows are acceptable. |
| Lifecycle and cleanup | Yes | Lease accounting, no await inside the scope, per-operation scope | Clean. Note N2. |
| YAML merged-key fix | Yes | Read `config.py:328-331`; the A2 YAML tests passed | Clean. A key node's tag is now checked before set membership. |
| Platform | Yes | Windows CPU only; Linux, GPU and CUDA kernels not run | `not_run` items listed below. |
| Tests adequacy | Yes | 3 mutants; pristine route probes without the autouse fixtures | F1 masking; F3. |
| Docs | Yes | N065, its index, `configs/README.md` | F4. |

## Non-blocking notes

- **N1:** Legacy getters raise inside true scopes. See "Related non-blocking risk" above.
- **N2:** A theoretical lease-leak window. An asynchronous `KeyboardInterrupt` arriving after `_TF32_USERS += 1` and lock release, but before `try:` (`resources.py:586-587`), would leak a counted lease. Only the main thread is affected; this is not reproducible deterministically.
- **N3:** `read_tf32` (`resources.py:525`) is no longer used by production code; only tests use it.
- **N4:** A joining user records its own `tf32_environment` observation without comparing it to the owner's. Lines 550-558 are changed; the behaviour is unchanged from before.
- **N5:** `local_editor`, `flux2_editor` and `qwen21_editor` store `self._precision` inside the scope before the exit validation runs. An exit failure propagates, so no result is published; the old evidence remains on the instance until the next operation. This is pre-existing.
- **N6:** The SAM provenance shape changed (five keys) without a protocol version change. A correction service and a SAM service of different versions fail with a validation error rather than a version mismatch. This is intentional per the handoff, but it is a deployment-skew risk.

## Tests, probes and mutants run

| Check | Command (canonical Python `-B -s -X faulthandler`, through `test_slot.py`, `-n 2`) | Result | Class |
|---|---|---|---|
| A2 and precision delta tests | `pytest tests/unit/test_r3_precision_a2.py tests/unit/test_r3_precision.py --hypothesis-profile=explore` | 170 passed, 71.69 s | unit, mock_contract, property, CPU selector probes |
| Hash scopes | `pytest tests/unit/test_evidence_hash_scopes.py` | 64 passed, 45.31 s | unit |
| Selector probes, fresh processes | Reviewer `probe.py`, 9 scenarios | As reported above | CPU live (selectors and tiny CPU kernels only) |
| Embedding route probes | Pristine; new-API owned baseline; legacy owned baseline | Refused; refused (F2); admitted with encode success | mock_contract (labelled tokenizer and model doubles) |
| SAM route probe | Two adapter test functions without the autouse fixture | Both refused (F1) | mock_contract |
| Parent probes | Original tree and the R3 mutant, CUDA/all parent `tf32`/`ieee` | Original refuses; mutant loses inheritance | CPU live (selectors only) |
| Mutants R1, R2, R3 | Copied tree; a2 + r3_precision, then fix1 + resources | All survived (170 and 101 passed each) | mutation |
| DLL symbol scan | ASCII count in `torch_cuda.dll`, `torch_cpu.dll`, `torch_python.dll` | `torch_cuda.dll` references `allowTF32CuBLAS` | static |

## not_run

- **Ruff and mypy:** no concrete suspicion; the author ran them on the same bytes.
- **Full suite and CI:** outside the reviewer's scope.
- **Remaining delta test files:** `test_r3_precision_fix1.py` and `test_resources.py` were not run on the unmutated tree; `test_qwen_embedding_backend.py`, `test_embedding_gemma2_backend.py`, `test_sam3_adapter.py` and the other fixture-only delta files were not run as files. The author's runs on the same bytes were sampled, not repeated.
- **Live or GPU-dependent work:** GPU, CUDA kernels, Linux, live SAM/editor/embedding, and the 47 environment-blocked nodes.
- **Author mutants M1-M6:** not replayed, because their targets are unchanged.

Scratch under `.tmp/rev-claude-a2/` (probe scripts, the three mutant trees, basetemps and caches) was deleted after this review was written. No source or tests were edited, and nothing was committed.
