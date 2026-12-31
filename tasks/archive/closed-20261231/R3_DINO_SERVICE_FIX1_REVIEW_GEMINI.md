> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

PASS

# Cross-Family Code Re-Review: R3-DINO-SERVICE (Fix Round 1)

**Review Target:** `DELTA.diff`, `src/`, `FIX_BRIEF.md`, `PRIOR_REVIEW_CLAUDE.md`, `PRIOR_REVIEW_GEMINI.md`  
**Reviewer:** Independent Cross-Family Delta Re-Reviewer (Decision 112 Step 5)  
**Date:** 2026-10-09  
**Verdict:** **PASS**  
**Total Finding Count:** 0 new findings (0 P0, 0 P1, 0 P2, 0 P3)

---

## 1. Executive Summary & Verdict Rationale

Fix Round 1 resolves all accepted findings from the initial Claude and Gemini reviews (C-F1, C-F2, C-F3, C-F4, G-F4, and PM Decision N1) while correctly recording non-blocking out-of-scope items (G-F5, G-F6, G-F7) as documented residuals. The rejected Gemini findings 1–3 (claiming non-existent PyTorch 2.14.0 and Transformers 5.17.0 APIs) were properly left unchanged per PM triage instructions.

Key architectural and behavioral fixes verified in the delta:
1. **C-F1 (Dtype Concurrency Drift):** Model instantiation exclusively requests `dtype=torch.float32`, keeping the process-wide default dtype unchanged during construction and preventing peer preprocessing from caching bf16-rounded constants. Parameter casting to configured precision occurs post-construction via `model.to()`, while explicitly preserving DINOv3's float32 RoPE `inv_freq` buffer. Invariant verified at load and encode boundaries.
2. **C-F2 (Pre-Compute Latch Separation):** Worst-case batch activation envelopes are validated at configuration time against RAM/worker-VRAM budgets. At runtime, pre-allocation activation refusals raise `DinoBatchRefusalError`, refusing the oversized batch without setting `self._fault` or latching service unavailability. Subsequent requests and `/health` continue normally. Compute/hardware faults remain latched.
3. **C-F3 (Configuration Consumption Guards):** Direct consumption tests were added asserting that `allow_tf32`, `cpu_threads`, and the multi-worker topology guard (missing discovered GPU with batch >= 2) take effect at runtime. The three surviving reviewer mutants were killed and the configuration audit table was updated with correct test names.
4. **C-F4 (Diagnostics & Loopback Security):** `select_listener` and `run_with_diagnostics` now explicitly handle DINO by selecting `settings.dino.api` and launching `dino_server.main`. In addition, `RuntimeSettings.loopback_test_security` now inspects `settings.dino.api`.
5. **G-F4 (Staging Error Code Preservation):** `stage_dino_snapshot` now preserves specific `DinoError` codes (e.g. `fp16_unqualified`, `resource_unavailable`) while maintaining staging directory cleanup and converting unexpected exceptions to `setup_refused`.
6. **N1 (Standalone Service Profiles):** DINO configuration blocks were extracted from `configs/dev.yaml` and `configs/linux-h200.yaml` into standalone service profiles (`configs/services/dino-dev-8gb.example.yaml` and `configs/services/dino-h200.example.yaml`). The canonical correction `runtime_config_sha256` digests were restored to their pre-DINO baseline, decoupling the correction pipeline from DINO model selection.
7. **Batch-1 Invariant:** All three standalone profiles configure `max_batch_size >= 4`. The contract invariant (`max_batch_size == 1` requires `worker_count >= 2`) and dynamic discovery reduction guard remain strictly enforced.

No regressions or new defects were found across the changed lines.

---

## 2. Per-Finding Status Table

| Finding ID | Severity | Description | Status | Evidence (Source & Tests) | Whole Bug Class Closed? |
|---|---|---|---|---|---|
| **C-F1** | P2 | Construction switches global default dtype, causing peer preprocessing drift | **FIXED** | `src/dino_backend.py:47-51,277-278,301,328-335,388-389`<br>`docs/note/N065-dino-service.md:380`<br>`tests/unit/test_dino_fix_round.py:1025-1126` | **Yes** — All models constructed in fp32; Module.to parameter cast; DINOv3 RoPE float32 buffer preserved; default dtype checked at load and encode; peer preprocessing invariant tested |
| **C-F2** | P2 | Pre-compute activation refusal latches permanent service fault | **FIXED** | `src/config.py:4132-4142,4150-4159`<br>`src/dino_backend.py:43-45,380-387`<br>`src/dino_service.py:286-290`<br>`tests/unit/test_dino_fix_round.py:1128-1160,1162-1213,1311-1326` | **Yes** — Configuration validates worst-case batch activation budget upfront; runtime pre-allocation refusal uses `DinoBatchRefusalError` (non-latching per-batch code); post-compute faults remain latched |
| **C-F3** | P3 | Untested consumption guards (`allow_tf32`, `cpu_threads`, missing GPU with batch >= 2); audit test names | **FIXED** | `tasks/R3_DINO_SERVICE_TASK.md:671-685`<br>`tests/unit/test_dino_fix_round.py:1215-1258,1260-1309` | **Yes** — Consumption asserted at loader/capacity boundary; 3 Claude mutants killed; audit table test names corrected |
| **C-F4** | P3 | Owned diagnostic selects wrong listener and module; loopback test security omits DINO listener | **FIXED** | `src/owned_service_diagnostics.py:607-608,616-620`<br>`src/config.py:5647-5648`<br>`tests/unit/test_dino_fix_round.py:1358-1364,1366-1405,1407-1449` | **Yes** — Explicit DINO branch selects `settings.dino.api` and dispatches `dino_server.main`; loopback security validates DINO listener |
| **G-F4** | P3 | Blanket staging exception handler masks specific `DinoError` codes | **FIXED** | `src/dino_artifacts.py:271-273`<br>`tests/unit/test_dino_fix_round.py:1335-1356` | **Yes** — Preserves specific `DinoError` codes (`error.code`) across cleanup; maps unexpected exceptions to `setup_refused`; cleans temp directory |
| **G-F5** | P3 | `idle_timeout_seconds` clamped to 0.0 diverges from `SPEC.md` range `[0.0, 600.0]` | **RECORDED-RESIDUAL** | `tasks/R3_DINO_SERVICE_TASK.md:787` | **N/A (Residual)** — Clamping to 0.0 satisfies Section 8 immediate VRAM drain; non-zero idle requires warm-pool budget approval |
| **G-F6** | P3 | `n4_preservation.py` client migration deferred | **RECORDED-RESIDUAL** | `tasks/R3_DINO_SERVICE_TASK.md:788` | **N/A (Residual)** — Decoupled client integration deferred to subsequent task to avoid mutating frozen float64 contracts |
| **G-F7** | P3 | EV-01..03 evaluation harness attacks lack tests | **RECORDED-RESIDUAL** | `tasks/R3_DINO_SERVICE_TASK.md:789` | **N/A (Residual)** — Evaluator harness is outside standalone service scope; boundary control fields rejected and tested |
| **N1** | PM Decision | Move DINO settings out of dev/H200 profiles to keep correction config hash intact | **FIXED** | `configs/dev.yaml:5-90`<br>`configs/linux-h200.yaml:94-180`<br>`configs/services/dino-dev-8gb.example.yaml`<br>`configs/services/dino-h200.example.yaml`<br>`tests/unit/test_auto_reference_off_golden.py:857-858`<br>`tests/unit/test_dino_fix_round.py:1328-1333`<br>`tests/unit/test_dino_service.py:1478-1486` | **Yes** — Standalone DINO profiles created; correction profiles have no DINO binding; golden hashes restored to pre-DINO values |

---

## 3. Detailed Finding Verifications

### 3.1 C-F1: Process-Wide Default Dtype Concurrency Race
- **Mechanism & Resolution:** In Hugging Face Transformers 5.17.0, `PreTrainedModel.from_pretrained` invokes `local_torch_dtype`, mutating `torch.set_default_dtype` for the duration of model loading. In multi-worker configurations, an active peer worker performing image preprocessing observed this temporary dtype, leading to float tensor creation and `@lru_cache` storage of bf16-rounded normalization constants. In Fix Round 1:
  - `construct_dino_model` is invoked with `dtype=torch.float32` (`src/dino_backend.py:301`). Because the requested dtype is float32, `local_torch_dtype` leaves the default dtype at float32.
  - Invariant assertion `torch.get_default_dtype() == torch.float32` guards entry in both `_load_sync` (lines 277-278) and `_encode_sync` (lines 388-389).
  - Parameters are cast to the configured precision via `self._model.to(device=self.device, dtype=getattr(torch, self.settings.dtype)).eval()` (line 331).
  - For DINOv3, `model.rope_embeddings.inv_freq` is initialized in float32 and would otherwise be cast by `Module.to`. The original unrounded float32 buffer is explicitly preserved and re-assigned to `inv_freq` on the target device (lines 328-335).
- **Test Evidence:** `tests/unit/test_dino_fix_round.py:1025-1126` (`test_peer_build_never_changes_preprocessing_dtype`) exercises both DINOv2 and DINOv3 under `bfloat16` and `float16` with real processors and a gated loader double holding `local_torch_dtype`. Preprocessing outputs during and after construction match the isolated baseline bit-for-bit (`rtol=0, atol=0`), and DINOv3 RoPE frequencies match reference float32 values.

### 3.2 C-F2: Pre-Compute Activation Budget Refusal Latching
- **Mechanism & Resolution:** Previously, an oversized native-resolution request triggering the pre-allocation eager-attention envelope check raised `DinoError("resource_unavailable")`, which set `self._fault` in `DinoService._worker_loop`, permanently failing the service. In Fix Round 1:
  - `DinoSettings.validate_contract` calculates worst-case batch activation bytes via `self.activation_bytes(self.max_batch_size, patch_tokens)` and rejects configurations exceeding `max_ram_bytes` (CPU) or `max_vram_bytes_per_worker` (CUDA) at startup (`src/config.py:4132-4142`).
  - Pre-allocation envelope refusals raise `DinoBatchRefusalError("resource_unavailable")` (`src/dino_backend.py:387`).
  - `DinoService._worker_loop` skips setting `self._fault` when `isinstance(error, DinoBatchRefusalError)` (`src/dino_service.py:286-290`). The individual futures of that batch fail with `resource_unavailable`, while subsequent requests and `/health` continue operating normally.
  - Post-compute failures (e.g. measured peak VRAM exhaustion) continue to raise standard `DinoError` and latch `self._fault`.
- **Test Evidence:**
  - `test_activation_budget_rejects_worst_case_batch` (`test_dino_fix_round.py:1128-1160`) verifies startup rejection of oversized configurations across families and devices.
  - `test_precompute_refusal_does_not_fault_service` (`test_dino_fix_round.py:1162-1213`) proves that a pre-compute refusal does not fault the service, `/health` remains 200, subsequent valid requests succeed, and clean teardown succeeds.
  - `test_compute_resource_failure_still_latches` (`test_dino_fix_round.py:1311-1326`) confirms post-compute faults latch.

### 3.3 C-F3: Consumption Testing for Topology, TF32, and Threads
- **Mechanism & Resolution:** Surviving reviewer mutants replaced `allow_tf32` with False, `cpu_threads` with 1, and the missing GPU topology guard with False without test failure. In Fix Round 1:
  - `test_load_consumes_precision_and_thread_configuration` (`test_dino_fix_round.py:1215-1258`) verifies at the staging/load boundary that `torch.set_num_threads` receives `cpu_threads` (3 and 7) and cuDNN/matmul receive the corresponding precision setting ("tf32" vs "ieee").
  - `test_missing_discovered_gpu_refused_with_microbatching` (`test_dino_fix_round.py:1260-1309`) tests discovery reducing 2 configured GPUs to 1 when `max_batch_size=2`, verifying immediate refusal with `DinoCapacityError("configured devices cannot be ignored")` before artifact loading or lease acquisition.
  - Configuration audit table test names in `tasks/R3_DINO_SERVICE_TASK.md:671-685` were updated with point-of-consumption test names.

### 3.4 C-F4: Diagnostic Listener & Loopback Test Security
- **Mechanism & Resolution:**
  - `owned_service_diagnostics.py:select_listener` (lines 607-608) now checks `elif kind == "dino": api = settings.dino.api`.
  - `owned_service_diagnostics.py:main` (lines 616-620) dispatches `dino_server.main(argv[1:])` rather than delegating to `cli.main`.
  - `config.py:5647-5648` appends `self.dino.api` to `listeners` in `RuntimeSettings.loopback_test_security`.
- **Test Evidence:**
  - `test_dino_diagnostic_selects_own_listener` and `test_dino_diagnostic_invokes_module_launcher` (`test_dino_fix_round.py:1358-1405`).
  - `test_loopback_test_security_checks_dino_listener` (`test_dino_fix_round.py:1407-1449`) validates loopback security rules across 4 failure cases (`plaintext`, `remote`, `proxy`, `no-key`).

### 3.5 G-F4: Staging Error Code Masking
- **Mechanism & Resolution:** `src/dino_artifacts.py:265-273` was updated so that when an exception occurs during `stage_dino_snapshot`:
  - `staged.close()` is called first. If cleanup fails, `DinoStagingCleanupError` is raised.
  - If `isinstance(error, DinoError)`, `DinoError(error.code) from None` is re-raised, preserving specific codes (`fp16_unqualified`, `resource_unavailable`).
  - Unexpected non-Dino exceptions are converted to `DinoError("setup_refused") from None`.
- **Test Evidence:** `test_staging_preserves_refusal_codes_and_cleanup` (`test_dino_fix_round.py:1335-1356`) tests preservation of `fp16_unqualified`, `resource_unavailable`, conversion of unexpected errors to `setup_refused`, and directory removal.

### 3.6 G-F5..F7: Residual Assessment
- **G-F5 (idle_timeout clamped to 0.0):** Correctly retained as recorded residual (`tasks/R3_DINO_SERVICE_TASK.md:787`). Section 8 requires immediate VRAM release on queue drain; relaxing to non-zero idle requires an explicit warm-pool profile and VRAM budget approval.
- **G-F6 (N4 migration deferral):** Correctly retained as recorded residual (`tasks/R3_DINO_SERVICE_TASK.md:788`). Migration of `n4_preservation.py` is planned as a separate follow-up task to prevent perturbing frozen float64 contracts.
- **G-F7 (EV-01..03 evaluation harness tests):** Correctly retained as recorded residual (`tasks/R3_DINO_SERVICE_TASK.md:789`). The current task is standalone service inference; dataset balance, split deduplication, and cross-family threshold evaluation belong to the separate GPU evaluation harness task. Service boundary field rejection is tested.

### 3.7 N1: Profile Isolation & Configuration Digest Restoration
- **Mechanism & Resolution:**
  - `dino` configuration block removed from `configs/dev.yaml` and `configs/linux-h200.yaml`.
  - Dedicated standalone profiles created: `configs/services/dino-dev-8gb.example.yaml` and `configs/services/dino-h200.example.yaml`.
  - Canonical golden digest pins restored in `tests/unit/test_auto_reference_off_golden.py:857-858` (`a44f05c4...` for dev.yaml and `c3ef2ea2...` for linux-h200.yaml).
- **Test Evidence:** `test_correction_profiles_have_no_dino_binding` (`test_dino_fix_round.py:1328-1333`) and `test_profiles_load` (`test_dino_service.py:1478-1486`).

---

## 4. Batch-1 Rule Compliance

The batch-1 rule mandates that `max_batch_size == 1` is valid only with at least 2 effective concurrent workers.
- **Service Profiles:**
  - `configs/services/dino-dev-8gb.example.yaml`: `max_batch_size: 4`, `worker_count: 1` (batch size >= 2).
  - `configs/services/dino-h200.example.yaml`: `max_batch_size: 16`, `worker_count: 2` (batch size >= 2).
  - `configs/services/dino.example.yaml`: `max_batch_size: 4`, `worker_count: 1` (batch size >= 2).
- **Validation Guard:** `src/config.py:4071-4072` explicitly enforces:
  ```python
  if self.max_batch_size == 1 and self.worker_count < 2:
      raise ValueError("DINO max_batch_size=1 requires worker_count >= 2; worker_count=1")
  ```
- **Discovery Reduction Guard:** In `src/dino_capacity.py` / `src/dino_service.py`, reduction of discovered workers to 1 under batch size 1 raises `DinoCapacityError`. Verified by `test_discovery_reduces_two_workers_to_one_refuses_batch_one` and `test_batch_one_requires_peer_load_before_inference`.

The batch-1 rule holds across all profiles and validation paths.

---

## 5. Review Conclusion

Attempt 1 Fix Round 1 addresses every triaged finding with sound architectural changes, sibling sweeps, and regression tests. No regressions or new defects were introduced in the delta.

**Final Verdict: PASS**  
**Finding Count: 0**
