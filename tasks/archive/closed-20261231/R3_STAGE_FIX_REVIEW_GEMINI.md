> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Stage Fix Review: R3 FLUX2-GEN Integration (Second Reviewer)

### Files Opened
- `notes/fix-brief.md`
- `notes/fix-delta.diff`
- `src/flux2_image_backend.py`
- `src/editor_safetensors.py`
- `src/managed_service_server.py`

## 1. Verdict
**PASS** — No P0–P2 blocking defects identified. All R3 fix-round objectives (F1–F7, R-1, R-2) are verified in changed lines and covered by tracked regression tests.

## 2. Objective Status (F1–F7, R-1, R-2)
| Item | Fixed as Class | File:Line | Tracked Test Name | Sibling Forms Open |
| :--- | :--- | :--- | :--- | :--- |
| **F1** | Yes | `src/flux2_image_backend.py:260-264,282-284` | `test_regular_operations_run_inside_owned_precision_scope`, `test_regular_operation_failure_and_cancellation_restore_precision`, `test_regular_operation_without_owned_precision_refuses_before_inference` | None (all regular operations route via `_regular_call`) |
| **F2** | Yes | `tests/unit/test_flux2_generation.py:160-164`, `tests/conftest.py:66-67` | `test_independent_devices_dispatch_both_operations_and_release_leases`, `test_cpu_float32_selection_reaches_pipeline_device` | None |
| **F3** | Yes | `tests/unit/test_reference_pass_execution.py:814` | `test_reference_pass_execution.py` (33 multipass tests via `outside_support_mode="gate"`) | None (test-only profile parameter, no runtime default) |
| **F4** | Yes | `tests/unit/test_editor_safetensors.py:1341-1351`, `tests/unit/test_flux2_generation_a2.py:385,399-401`, `tests/unit/test_r3_precision.py:467,517`, `tests/unit/test_r3_precision_fix1.py:489` | `test_independent_materialized_budgets_before_loader_or_device`, `test_safetensors_device_budget_before_runtime_import`, `test_float32_budget_refuses_before_pipeline_loader` | None |
| **F5** | Yes | `configs/flux2-klein-native-mask.example.yaml:10-12`, `configs/qwen-image-2-1.example.yaml:34-36` | Comment-example extractor compatibility (relocated policy block above D3 examples) | None |
| **F6** | Yes | `src/editor_safetensors.py:915,966-981,1010` | `test_float32_streaming_admission_bound_follows_validated_device`, `test_safetensors_load_refuses_unknown_device_before_model_import` | None (unified `_materialization_budget_bytes` across routes) |
| **F7** | Yes | `src/managed_service_server.py:556-559` | `test_listener_evidence_digests_bind_selected_tf32_policy`, `test_generation_digest_binds_selected_loader_leaves`, `test_generation_digest_still_ignores_native_edit_inference` | None (`generation_listener_digest` bound; requalification note noted) |
| **R-1** | Yes | `tests/unit/test_flux2_generation_a2.py:410-443` | `test_concurrent_global_edits_are_never_batched_together` | None |
| **R-2** | Yes | `tests/unit/test_flux2_generation_a2.py:445-459` | `test_enabled_global_edit_requires_images_edit_listener` | None |

## 3. Findings in Changed Lines Only
- **No P0–P2 defects found.**
- **P3 (Operational / Evidence Invalidation)**: `src/managed_service_server.py:556-559`. Binding `allow_tf32`, `weights_variant`, `artifact_manifest_sha256`, and `enable_model_cpu_offload` into `generation_listener_digest` deliberately invalidates generation deployment digests for existing committed evidence runs, requiring requalification as scheduled in the handoff.
- **Verification of Critical Guards**:
  - *TF32 Scope Lifecycle*: `torch_tf32_scope(torch, self.config.allow_tf32)` in `src/flux2_image_backend.py:260` wraps `pipeline(...)` execution and restores selectors/releases leases upon return, exception, and cancellation (`BaseException` / `asyncio.CancelledError`); zero process state leaks across invocations.
  - *Precision Provenance*: Set prior to inference (`:261-263`) on backend instance; returned results via `_result` project non-None `_precision`, `_precision_owner`, and `_precision_environment`.
  - *Digest Sensitivity*: Digested listener hashes (`generation_listener_digest`, `global_edit_listener_projection`, `edit_evidence_projection`) diverge on `allow_tf32` and loader leaf toggles across FLUX.2, Qwen-Image, and SDXL.
  - *Hardware Budget Enforcement*: `_materialization_budget_bytes` (`src/editor_safetensors.py:966-981`) enforces RAM budget only on CPU, preserves `min(RAM, VRAM - reserve)` on CUDA, and raises `unsupported_runtime` for unrecognized devices (`mps`, `None`).
  - *Preflight Ordering*: `require_owned_torch_precision` precedes `preflight_safetensors_package` (`:908`), while heavyweight `diffusers` loader import remains deferred after admission check (`:921`).
  - *Labelled Doubles*: Test doubles in `test_flux2_generation.py`, `test_flux2_generation_a2.py`, and `test_editor_safetensors.py` are labelled, emulate selector contracts, and do not bypass admission or device checks.

## 4. What Could Not Be Checked
- Live CUDA/VRAM hardware execution and hardware-level matmul speedups (reviewed statically on CPU environment without GPU).
- Live Diffusers weight pipeline loading against real FLUX.2 checkpoints (offline review without model weights).
- Live execution of test commands (prohibited by instructions: "run no commands").
- Historical evidence files needing requalification outside this workspace.
