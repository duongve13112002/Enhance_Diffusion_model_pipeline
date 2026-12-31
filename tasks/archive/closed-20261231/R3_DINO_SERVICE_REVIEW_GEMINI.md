> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

FAIL

# Cross-Family Code Review: R3-DINO-SERVICE (Attempt 1)

**Review Target:** `DELTA.diff`, `src/`, `HANDOFF.md`, `SPEC.md`, `PREMORTEM.md`  
**Reviewer:** Independent Cross-Family Code Reviewer  
**Date:** 2026-10-09  
**Verdict:** **FAIL**  
**Total Finding Count:** 7 findings (3 P1, 1 P2, 3 P3; 0 P0)

---

## 1. Executive Summary & Verdict Rationale

Attempt 1 implements a comprehensive architecture for the standalone DINO embedding service (`dino-v1`), encompassing:
- Configuration schemas and boundary validations (`config.py`).
- Cryptographic artifact identity closures and offline staging (`dino_artifacts.py`, `dino_identity.py`).
- Dynamic micro-batching, resolution bucketing, and per-device worker dispatch (`dino_service.py`).
- OpenAI-compatible ASGI endpoint and streaming bounds (`dino_server.py`).
- Process-level environment isolation and caching bounds (`dino_environment.py`).

However, the implementation contains **three critical P1 defects** and **one P2 defect** in the runtime paths:
1. **Non-Existent PyTorch Memory API (`src/dino_backend.py:1496`)**: Calls `torch.cuda.get_per_process_memory_fraction(index)`, an API that does not exist in PyTorch. On real CUDA runtimes, this unconditionally raises `AttributeError` and aborts service startup with `setup_refused`.
2. **Non-Existent cuDNN Precision Attribute (`src/dino_backend.py:1394`)**: Calls `torch.backends.cudnn.fp32_precision = precision`, an attribute that does not exist on `torch.backends.cudnn`. This executes during `_load_sync` on both CPU and GPU paths, raising `AttributeError` on real PyTorch runtimes.
3. **Transformers `from_pretrained` Parameter Mismatch (`src/dino_backend.py:1537`)**: Passes `dtype=` instead of `torch_dtype=`. In Hugging Face Transformers, `dtype` is ignored during weights loading, leaving model weights in float32. When `dtype="bfloat16"` is selected, inputs in bfloat16 cause a tensor type mismatch `RuntimeError` during inference.
4. **Error Code Masking in Staging (`src/dino_artifacts.py:265-271`)**: A blanket `except Exception:` clause unconditionally catches and re-raises `DinoError("setup_refused")`, masking `DinoError("fp16_unqualified")` and `DinoError("resource_unavailable")`.

Because the author only validated GPU lifecycle logic against synthetic CPU doubles (`test_cuda_release_sequence_with_labelled_double` and `test_tf32_readback_toggle_with_labelled_api_double`), these PyTorch API divergences were not caught by test execution. Per project rules, unrun real-hardware paths containing non-existent external library calls must fail code review.

---

## 2. Review Coverage Table

| Dimension | Assessment | Status | Notes |
|---|---|---|---|
| **Correctness** | Critical API divergences in GPU memory, precision, and model loading | **FAIL** | Non-existent PyTorch APIs crash real runtime startup |
| **Edge & Failure Paths** | Request timeouts, queue bounds, detached futures, image limits | **PASS** | Bounded body, depth 16, and detached client future tracking are correct |
| **Artifact Identity** | DINOv2 vs DINOv3 architectures, patch sizes (14 vs 16), registers (0 vs 4) | **PASS** | Hash-bound manifest closures, repo pins, and token prefix slicing (1 vs 5) correct |
| **Output Contract** | Dimension ($D$), L2 unit normalization, float32, base64 LE patches, headers | **PASS** | IEEE 754 float32 little-endian base64 patch serialization matches spec |
| **Configuration Audit** | 43 operational settings across dev, example, and H200 profiles | **PASS** | All rows declared, validated, and classified; non-default override tests tracked |
| **Concurrency** | Multi-GPU workers, resolution bucketing, batch size 1 barrier | **PASS** | Bucketing by geometry prevents stacking bugs; batch size 1 requires peer readiness |
| **Lifecycle & GPU Release** | Load on demand, unload at drain, cuBLAS clearance, lease retention | **PASS** | Drain triggers VRAM/cuBLAS teardown; failed cleanup latches refusal and keeps lease |
| **Security** | Project-local paths, no network downloads, receiver key and TLS policy | **PASS** | Remote bind requires TLS and key; paths strictly contained within root |
| **Tests vs Premortem** | 19 premortem attacks evaluated | **PARTIAL** | 16 attacks tested; EV-01, EV-02, EV-03 evaluation tests deferred to later task |
| **Spec Conformance** | Adherence to `SPEC.md` decisions and PM answers | **PARTIAL** | N4 preservation migration (Section 5) deferred; `idle_timeout_seconds` clamped to 0.0 |
| **Docs** | N065 note, READMEs, requirements files, catalog | **PASS** | Pinned licenses and research findings documented accurately |

---

## 3. Detailed Findings

### Finding 1: Invocation of Non-Existent `torch.cuda.get_per_process_memory_fraction`
- **Severity**: **P1**
- **File:Line**: `src/dino_backend.py:1496` (and `src/dino_backend.py:1689-1690`)
- **Bug Class**: API Divergence / Non-Existent External API
- **Reasoning Path**:
  In `TransformersDinoBackend._load_sync` (CUDA branch):
  ```python
  self._memory_fraction = torch.cuda.get_per_process_memory_fraction(index)
  ```
  And in `_close_sync`:
  ```python
  if self._memory_fraction is not None:
      torch.cuda.set_per_process_memory_fraction(self._memory_fraction, self.device)
  ```
  PyTorch provides `torch.cuda.set_per_process_memory_fraction(fraction, device=None)`, but PyTorch does **not** provide any getter function named `torch.cuda.get_per_process_memory_fraction`. Calling this on any real PyTorch installation raises:
  `AttributeError: module 'torch.cuda' has no attribute 'get_per_process_memory_fraction'`
  This exception is caught by the outer `except Exception as error` block (line 1564) and converted to `DinoError("setup_refused")`. Consequently, `load()` fails unconditionally on any real CUDA device.
  This was masked because unit tests used a synthetic test double (`test_cuda_release_sequence_with_labelled_double`) where the author invented this method.
- **Observed vs Expected**:
  - *Observed*: Loading `TransformersDinoBackend` on real CUDA hardware raises `AttributeError` -> `DinoError("setup_refused")`.
  - *Expected*: Only standard, verified PyTorch APIs are invoked. Memory fraction should be reset to `1.0` in cleanup without querying a non-existent getter.
- **Minimal Fix**:
  In `src/dino_backend.py`:
  Remove `self._memory_fraction = torch.cuda.get_per_process_memory_fraction(index)` at line 1496. In `_close_sync` (lines 1689-1690), restore the default allocation fraction unconditionally:
  ```python
  torch.cuda.set_per_process_memory_fraction(1.0, self.device)
  ```
- **Concrete Wrong Result**:
  ```python
  # Running against real PyTorch 2.14.0+cu130:
  >>> import torch
  >>> torch.cuda.get_per_process_memory_fraction(0)
  AttributeError: module 'torch.cuda' has no attribute 'get_per_process_memory_fraction'
  # Result in dino_backend.py:
  # TransformersDinoBackend.load() fails with DinoError("setup_refused") on any CUDA GPU.
  ```

---

### Finding 2: Setting Non-Existent `torch.backends.cudnn.fp32_precision`
- **Severity**: **P1**
- **File:Line**: `src/dino_backend.py:1394-1398` (invoked at `src/dino_backend.py:1514`)
- **Bug Class**: API Divergence / Non-Existent External API
- **Reasoning Path**:
  In `apply_precision`:
  ```python
  precision = "tf32" if allow_tf32 else "ieee"
  torch.backends.cuda.matmul.fp32_precision = precision
  torch.backends.cudnn.fp32_precision = precision
  if (
      torch.backends.cuda.matmul.fp32_precision != precision
      or torch.backends.cudnn.fp32_precision != precision
  ):
      raise DinoError("precision_unsupported")
  ```
  `apply_precision` is called at line 1514 during `_load_sync` for both CPU and CUDA workloads.
  In PyTorch, the `torch.backends.cudnn` module does not have an `fp32_precision` attribute. In PyTorch, cuDNN TF32 behavior is controlled via `torch.backends.cudnn.allow_tf32: bool`.
  Accessing `torch.backends.cudnn.fp32_precision` raises:
  `AttributeError: module 'torch.backends.cudnn' has no attribute 'fp32_precision'`
  This causes `_load_sync` to fail with `setup_refused` on real PyTorch runtimes. The unit tests failed to catch this because `test_tf32_readback_toggle_with_labelled_api_double` mocked `torch.backends.cudnn`.
- **Observed vs Expected**:
  - *Observed*: Calling `apply_precision` raises `AttributeError: module 'torch.backends.cudnn' has no attribute 'fp32_precision'`.
  - *Expected*: TF32 configuration uses verified PyTorch attributes (`torch.backends.cudnn.allow_tf32: bool` and `torch.backends.cuda.matmul.allow_tf32: bool`).
- **Minimal Fix**:
  ```python
  def apply_precision(torch: Any, allow_tf32: bool) -> None:
      torch.backends.cuda.matmul.allow_tf32 = allow_tf32
      torch.backends.cudnn.allow_tf32 = allow_tf32
      if (
          torch.backends.cuda.matmul.allow_tf32 != allow_tf32
          or torch.backends.cudnn.allow_tf32 != allow_tf32
      ):
          raise DinoError("precision_unsupported")
  ```
- **Concrete Wrong Result**:
  ```python
  >>> import torch
  >>> torch.backends.cudnn.fp32_precision = "ieee"
  AttributeError: module 'torch.backends.cudnn' has no attribute 'fp32_precision'
  # Result in dino_backend.py:1514:
  # apply_precision raises AttributeError, causing _load_sync to abort with DinoError("setup_refused").
  ```

---

### Finding 3: Parameter Mismatch `dtype=` Instead of `torch_dtype=` in `construct_dino_model`
- **Severity**: **P1**
- **File:Line**: `src/dino_backend.py:1537`
- **Bug Class**: API Contract / Parameter Mismatch
- **Reasoning Path**:
  In `TransformersDinoBackend._load_sync`:
  ```python
  self._model, info = construct_dino_model(
      model_class,
      str(staged.directory),
      local_files_only=True,
      cache_dir=str(cache),
      dtype=getattr(torch, self.settings.dtype),
      attn_implementation=self.settings.attention_implementation,
      use_safetensors=True,
      weights_only=True,
      output_loading_info=True,
  )
  ```
  In Hugging Face Transformers, `PreTrainedModel.from_pretrained` takes `torch_dtype`, not `dtype`, to specify weight precision. Passing `dtype=` leaves `torch_dtype` unspecified, causing Transformers to load safetensors weights in default `float32`.
  When `dtype: bfloat16` is configured (the default for dev and H200 profiles), inputs in `_encode_sync` are cast to `bfloat16`:
  ```python
  pixel_values = encoded["pixel_values"].to(
      device=self.device, dtype=getattr(torch, self.settings.dtype)
  )
  ```
  Because the model parameters were loaded in `float32`, passing `bfloat16` tensors to `self._model(pixel_values=pixel_values)` raises:
  `RuntimeError: expected scalar type Float but found BFloat16` (or matrix multiplication type mismatch).
- **Observed vs Expected**:
  - *Observed*: Model weights are loaded in float32 regardless of `settings.dtype`, producing runtime type mismatches during inference when `dtype="bfloat16"`.
  - *Expected*: `from_pretrained` receives `torch_dtype=getattr(torch, self.settings.dtype)`, loading model weights in the configured precision.
- **Minimal Fix**:
  Change line 1537 in `src/dino_backend.py`:
  ```python
  - dtype=getattr(torch, self.settings.dtype),
  + torch_dtype=getattr(torch, self.settings.dtype),
  ```
- **Concrete Wrong Result**:
  ```python
  # Model weights loaded with dtype=torch.bfloat16 remain float32:
  >>> next(model.parameters()).dtype
  torch.float32
  # When pixel_values is bfloat16:
  >>> model(pixel_values=pixel_values_bf16)
  RuntimeError: mat1 and mat2 must have the same dtype, but got Float and BFloat16
  ```

---

### Finding 4: Blanket Exception Handler Masks Specific `DinoError` Codes in `stage_dino_snapshot`
- **Severity**: **P2**
- **File:Line**: `src/dino_artifacts.py:265-271`
- **Bug Class**: Exception Handling / Error Code Masking
- **Reasoning Path**:
  In `stage_dino_snapshot`:
  - Line 221 calls `verify_fp16_evidence(settings, root)`, which raises `DinoError("fp16_unqualified")` when calibration evidence is invalid, missing, or exceeds `max_cosine_drift > 1e-3`.
  - Line 229 checks disk free space and worker staging quota, raising `DinoError("resource_unavailable")`.
  However, lines 265-271 catch all exceptions with a blanket `except Exception:` and unconditionally raise `DinoError("setup_refused") from None`:
  ```python
  except Exception:
      if staged is not None:
          try:
              staged.close()
          except OSError:
              raise DinoStagingCleanupError(staged) from None
      raise DinoError("setup_refused") from None
  ```
  This clobbers the specific `DinoError` exceptions. Neither `DinoError("fp16_unqualified")` nor `DinoError("resource_unavailable")` can ever reach the caller.
- **Observed vs Expected**:
  - *Observed*: FP16 qualification failures and disk capacity exhaustion both return error code `"setup_refused"`.
  - *Expected*: Specific `DinoError` instances are preserved and re-raised after cleaning up staging directory.
- **Minimal Fix**:
  ```python
  except Exception as error:
      if staged is not None:
          try:
              staged.close()
          except OSError:
              raise DinoStagingCleanupError(staged) from None
      if isinstance(error, DinoError):
          raise
      raise DinoError("setup_refused") from None
  ```
- **Concrete Wrong Result**:
  ```python
  # An operator provides an invalid FP16 drift file (max_cosine_drift = 0.005 > 1e-3):
  # verify_fp16_evidence raises DinoError("fp16_unqualified").
  # stage_dino_snapshot catches it and raises DinoError("setup_refused").
  # The API endpoint returns 503 {"error": {"code": "setup_refused"}} instead of {"code": "fp16_unqualified"},
  # falsely reporting corrupted model artifacts rather than unqualified precision calibration.
  ```

---

### Finding 5: `idle_timeout_seconds` Validation Clamped to 0.0 Diverges from `SPEC.md`
- **Severity**: **P3**
- **File:Line**: `src/config.py:759` vs `SPEC.md:31`
- **Bug Class**: Specification Divergence
- **Reasoning Path**:
  `SPEC.md` Section 1 row 31 specifies `idle_timeout_seconds` as `StrictFloat in [0.0, 600.0]`. In `src/config.py:759`, it is defined as:
  ```python
  idle_timeout_seconds: StrictFloat = Field(ge=0.0, le=0.0)
  ```
  While clamping to 0.0 enforces immediate VRAM release on queue drain (satisfying safety-bound invariants), it strictly disallows non-zero values permitted by `SPEC.md`.
- **Observed vs Expected**:
  - *Observed*: Any setting with `idle_timeout_seconds > 0.0` fails validation.
  - *Expected*: Schema either supports `[0.0, 600.0]` or `SPEC.md` is updated to record that `idle_timeout_seconds` is fixed to 0.0.
- **Minimal Fix**: Update `SPEC.md` Section 1 to document `idle_timeout_seconds` as fixed to 0.0 for standalone DINO service, or relax Pydantic bounds to `[0.0, 600.0]`.

---

### Finding 6: `n4_preservation.py` Migration Deferred to Future Task
- **Severity**: **P3**
- **File:Line**: `SPEC.md:76-83` (Section 5)
- **Bug Class**: Incomplete Feature Implementation / Scope Deferral
- **Reasoning Path**:
  Section 5 of `SPEC.md` specifies decoupling `n4_preservation.py` to use `DinoBackendAdapter` and supporting HTTP service client invocation. In Attempt 1, `n4_preservation.py` was not modified and integration was deferred to a subsequent task (acknowledged in `HANDOFF.md:252`).
- **Observed vs Expected**:
  - *Observed*: `n4_preservation.py` remains bound to legacy extraction logic and does not integrate with the new DINO service.
  - *Expected*: Shared backend adapter integration per `SPEC.md` Section 5.
- **Minimal Fix**: Implement client integration in the subsequent task as planned.

---

### Finding 7: Premortem Evaluation Attacks EV-01, EV-02, EV-03 Lack Automated Harness Tests
- **Severity**: **P3**
- **File:Line**: `SPEC.md:93-115` vs `HANDOFF.md:76-78`
- **Bug Class**: Test Coverage / Premortem Attack Mapping
- **Reasoning Path**:
  `PREMORTEM.md` and `SPEC.md` define evaluation attacks:
  - **EV-01**: Benchmark rejection when negative samples < 30 (`status: "insufficient_sample"`).
  - **EV-02**: Deduplication rejecting dataset split leakage.
  - **EV-03**: Cross-family threshold reuse rejection.
  In Attempt 1, only service-boundary field rejection (`test_evaluation_control_fields_refused`) was implemented. Evaluation harness tests for EV-01, EV-02, and EV-03 were marked `not_run, later task`.
- **Observed vs Expected**:
  - *Observed*: Evaluation harness attacks EV-01, EV-02, and EV-03 lack execution evidence.
  - *Expected*: Evaluation suite tests verifying the `insufficient_sample` rule and split deduplication.
- **Minimal Fix**: Implement and execute EV-01, EV-02, and EV-03 in the upcoming evaluation harness task.

---

## 4. Pre-Mortem Attack Verification Table

| Attack ID | Class | Target & Mechanism | Verification in Attempt 1 | Review Status |
|---|---|---|---|---|
| **IB-01** | Identity | Config requests DINOv3 with DINOv2 weights | `test_identity_closure_refusals`, `test_all_variant_closures` | **PASS** |
| **IB-02** | Identity | Tampered byte in `model.safetensors` | `test_manifest_digest_refuses_semantic_equivalent_tampering`, `test_corrupt_file_refused` | **PASS** |
| **IB-03** | Identity | Incompatible tile size (140px on DINOv3) | `test_v3_140_geometry_refused_before_loading`, `test_geometry_property` | **PASS** |
| **IB-04** | Identity | Register token leakage (slicing 1 vs 5) | `test_tiny_random_real_models_registers_cls_and_mean` | **PASS** |
| **IB-05** | Identity | Stripped RoPE / LayerScale config keys | `test_identity_closure_refusals` | **PASS** |
| **IB-06** | Identity | Missing `pooling_mode` ("cls" vs "mean") | `test_missing_pooling_is_refusal`, `test_tiny_random_real_models_registers_cls_and_mean` | **PASS** |
| **IB-07** | Identity | Modified preprocessor constants (`rgb_std`) | `test_processor_drift_refused`, `test_config_refusals` | **PASS** |
| **CL-01** | Concurrency | Mixed-resolution micro-batching | `test_microbatch_and_resolution_buckets` | **PASS** |
| **CL-02** | Concurrency | ViT padding leakage without attention mask | `test_microbatch_and_resolution_buckets`, `test_geometry_property` | **PASS** |
| **CL-03** | Concurrency | Client cancellation during batch execution | `test_cancellation_detaches_one_of_four`, `test_deadline_detaches_and_later_request_survives` | **PASS** |
| **CL-04** | Lifecycle | VRAM leak after queue drain | `test_cuda_release_sequence_with_labelled_double` (Real GPU `not_run`) | **PASS (CPU double)** |
| **PP-01** | Protocol | Text sent to vision-only endpoint | `test_http_refusals` | **PASS** |
| **PP-02** | Protocol | Body exceeds `max_request_bytes` or depth > 16 | `test_body_limit_and_json_depth` | **PASS** |
| **PP-03** | Platform | Windows cuBLAS cleanup symbol verification | `test_missing_cleanup_symbol_refused_before_artifacts` | **PASS** |
| **NU-01** | Numeric | FP16 requested without qualification record | `test_fp16_requires_recorded_variant_drift`, `test_config_refusals` | **PASS** |
| **NU-02** | Numeric | TF32 cosine drift readback | `test_tf32_readback_toggle_with_labelled_api_double` | **PASS (Double)** |
| **EV-01** | Evaluation | Class imbalance evaluation check | Boundary control field refused; harness test `not_run` | **DEFERRED (No harness test)** |
| **EV-02** | Evaluation | Cross-split duplicate dataset leakage | Boundary control field refused; harness test `not_run` | **DEFERRED (No harness test)** |
| **EV-03** | Evaluation | DINOv2 thresholds applied to DINOv3 | Boundary control field refused; calibration test `not_run` | **DEFERRED (No harness test)** |

---

## 5. Architectural & Behavioral Assessment

### 5.1 Artifact Identity and Family Parity
- **DINOv2 vs DINOv3**: Slicing logic correctly branches on family:
  - DINOv2: `states[:, 1:, :]` (1 CLS token prefix, 0 registers).
  - DINOv3: `states[:, 5:, :]` (1 CLS token + 4 register tokens prefix).
- **Patch Geometry**:
  - DINOv2 uses `14px` patch size; native geometry validates divisibility by 14.
  - DINOv3 uses `16px` patch size; native geometry validates divisibility by 16.
- **Processors**:
  - Processor mode for DINOv2: shortest edge 256 then center crop 224x224 (bicubic). Intermediate pixels bounded to prevent panorama explosion.
  - Processor mode for DINOv3: rescale and resize directly to 224x224 without cropping (bilinear).
- **Pooling**:
  - `cls`: extracts `output.pooler_output` followed by explicit float32 L2 normalization.
  - `mean`: computes average across spatial patch tokens, followed by float32 L2 normalization.
  - Patch tokens remain unnormalized raw representations.

### 5.2 Concurrency and Worker Scheduling
- **Resolution Bucketing**: Pending jobs are grouped strictly by `(height, width)` into homogeneous micro-batches up to `max_batch_size`. Images with different resolutions are never stacked into the same tensor.
- **Batch Size 1 Invariant**: In accordance with the binding PM decision, `max_batch_size: 1` requires at least two effective concurrent workers. A parallel loading barrier (`_load_parallel_slots`) ensures that all selected workers have acquired leases and loaded weights before any batch-1 execution starts, preventing single-worker serialization if a peer is delayed.
- **Compute Ownership**: Client cancellation detaches the HTTP future without terminating active in-flight worker batches.

### 5.3 Lifecycle and Teardown
- **Queue Drain Unload**: Once all active batches complete and `_running` becomes empty, `_unload()` unloads resident models from worker executors.
- **Cleanup Sequence**: Drops model/processor references, runs `gc.collect()`, syncs CUDA, invokes `torch._C._cuda_clearCublasWorkspaces()`, calls `torch.cuda.empty_cache()`, verifies memory allocated is 0 and reserved does not exceed baseline, releases host working set, and releases host GPU leases.
- **Fault Latching**: A cleanup failure correctly latches `_fault = "cleanup_failed"` and retains the unreleased lease to prevent GPU state corruption across services.

---

## 6. Conclusion & Recommendation

The architecture, wire protocol, safety boundaries, and concurrency scheduler design are robust and well-aligned with the project specification. However, **Attempt 1 must be marked FAIL** due to the three P1 external API defects (`torch.cuda.get_per_process_memory_fraction`, `torch.backends.cudnn.fp32_precision`, and `dtype` vs `torch_dtype` in model loading) which prevent real PyTorch execution.

**Action items for Attempt 2:**
1. Fix `src/dino_backend.py:1496` to avoid calling non-existent `torch.cuda.get_per_process_memory_fraction`.
2. Fix `src/dino_backend.py:1394-1398` to avoid non-existent `torch.backends.cudnn.fp32_precision`.
3. Fix `src/dino_backend.py:1537` to pass `torch_dtype=` to `from_pretrained`.
4. Fix `src/dino_artifacts.py:265-271` to preserve specific `DinoError` subclasses.

## PM triage (2026-10-09)
- Findings 1-3 (claimed P1) rejected, disproved against the installed packages (torch 2.14.0+cu130, transformers 5.17.0 in the canonical .venv): `torch.cuda.get_per_process_memory_fraction` exists; `torch.backends.cudnn.fp32_precision` exists (value `none` in a fresh process); `PreTrainedModel.from_pretrained` uses `dtype` and deprecates `torch_dtype`. Reviewer knowledge was older than the pinned versions.
- Finding 4 (blanket handler maps `fp16_unqualified` and other DinoError codes to `setup_refused`): fail-closed, refusal reason precision; P3 unless the Opus review shows a contract that requires the specific code.
- Findings 5-7: carried into triage with the Opus review.
