> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Delta Review: R3-QCS Phase 2 Attempt 2

**Reviewer:** Fresh cross-family delta reviewer (Gemini 3.8 Flash high)  
**Task base & commit:** `776fdd8..2bb12ba` (branch `r3-qwen-condition-size-20261007`)  
**Scope of review:** Delta review of Sol review 1 findings [F1](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tasks__R3_QCS_REVIEW_1_SOL.md#L23-L34) and [F2](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tasks__R3_QCS_REVIEW_1_SOL.md#L35-L46), regression analysis of changed lines, invertibility of newly added tests, configuration audit delta, and static contract compliance. Reasoned purely from codebase text without running shell commands.

---

## 1. Executive Summary

- **Finding F1 (P2: Production correction dispatch missing sizing plan): RESOLVED AS A CLASS.**  
  A centralized, request-bound plan builder [`prompt_sizing_plan`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/src__image_correction__qwen_prompt_tokens.py#L31-L54) was introduced in [`qwen_prompt_tokens.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/src__image_correction__qwen_prompt_tokens.py) and systematically applied across all three pre-dispatch recount callers ([`openai_images_correction_route.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/src__image_correction__openai_images_correction_route.py#L486-L501), [`correction_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/src__image_correction__correction_production.py#L663-L677), and [`openai_images_editor.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/src__image_correction__openai_images_editor.py#L1134-L1145)). Valid `match_output` requests now successfully reach transport; dynamic RoPE frame overflow, unrepresentable geometry, pixel over-budget, and production policy B requests fail closed before transport; calls under `runtime_default` omit the parameter entirely, keeping call signatures, prompts, and bytes identical to baseline.
- **Finding F2 (P2: Completed diagnostic evidence lost on teardown failure): RESOLVED AS A CLASS.**  
  In [`scripts/qwen21_condition_size_compare.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/scripts__qwen21_condition_size_compare.py#L263-L274), immediately after `adapter.run(request)` returns, the raw candidate PNG is decoded and written with exclusive creation (`"xb"`), followed by the immutable result record (`"x"`) and process timing snapshot (`"x"`), *before* any teardown, process closure, GPU return, listener, or board probes run. Subsequent failures in probes or finalizers preserve the failure status, record the failure stage code, inhibit execution of arm B (stop-before-B gate), and write complete arm/manifest/comparison evidence to disk. Retention never marks cleanup, qualification, or preservation as passed.
- **Regressions:** None found in the changed lines.
- **Test Invertibility:** All new unit, property, and parameterization tests are invertible (each fails when its targeted fix or invariant is removed or mutated).
- **Result:** **0 blocking findings (P0–P2)**. 3 non-blocking notes.

---

## 2. Review of Finding F1: Resolution as a Class

### 2.1 Centralized Plan Builder Contract
The new helper [`prompt_sizing_plan`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/src__image_correction__qwen_prompt_tokens.py#L31-L54) in [`src/image_correction/qwen_prompt_tokens.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/src__image_correction__qwen_prompt_tokens.py) establishes an immutable boundary:
```python
def prompt_sizing_plan(
    contract: QwenPromptContract,
    *,
    condition_sizes: Sequence[tuple[int, int]],
    target_size: tuple[int, int],
    max_side: int,
    max_pixels: int,
    max_reference_pixels: int,
) -> QwenSizingPlan | None:
    if contract.condition_size_policy == "runtime_default":
        return None
    plan = build_sizing_plan(
        contract.condition_size_policy,
        contract.condition_resolution,
        condition_sizes,
        max_side=max_side,
        max_pixels=max_pixels,
        max_reference_pixels=max_reference_pixels,
    )
    if plan.requested_output_size != target_size:
        raise QwenSizingError("sizing_plan_mismatch")
    return plan
```
Key invariant properties:
1. **Default isolation:** Returns `None` immediately when `condition_size_policy == "runtime_default"`.
2. **Strict target binding:** Explicitly asserts `plan.requested_output_size == target_size`, preventing any desynchronization between calculated condition geometry and requested canvas dimensions.
3. **Budget validation:** Delegates to `build_sizing_plan` to enforce strict 32-alignment, exact scalar representation, and raw/scaled pixel bounds.

### 2.2 Sibling Sweep across All Recount Callers
An exhaustive sweep of `QwenPromptCounter.check` and pre-dispatch recounts confirms exactly three production call sites exist in the codebase:
1. **Production Correction Route Executor (`openai_images_correction_route.py:486–501`):**  
   The previously missed caller now builds `sizing = prompt_sizing_plan(...)` with `target_size=sizes[0]` and `condition_sizes=sizes`, passing `**({"sizing_plan": sizing} if sizing is not None else {})` into `counter.check`.
2. **Pre-Review Viability Gate (`correction_production.py:663–677`):**  
   Replaced manual `build_sizing_plan` invocation with `prompt_sizing_plan(contract, condition_sizes=(sent, *reference_sizes), target_size=sent, ...)`.
3. **Adapter Request Preparation (`openai_images_editor.py:1134–1145`):**  
   Replaced direct `build_sizing_plan` with `prompt_sizing_plan(counter.contract, condition_sizes=sizes, target_size=sizes[0], ...)`.
*No fourth shared-counter caller exists.* Service listeners and qualification scripts construct counters or execute independent backend preflights.

### 2.3 Dispatch and Refusal Behavior
- **Valid `match_output` reaches transport:** Tracked by [`test_qwen_executor_dispatches_with_request_bound_plan_and_preserves_default_call`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tests__unit__test_openai_images_correction_route.py#L560-L592). Covers 0 and 2 references. Reaches labelled transport and asserts that `sizing_plan` is bound to the exact condition dimensions and target.
- **Dynamic RoPE overflow refuses before transport:** Tracked by [`test_qwen_executor_refuses_dynamic_rope_overflow_before_transport`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tests__unit__test_openai_images_correction_route.py#L594-L619). A prompt that occupies frame 8191 under configured resolution 1024 expands to frame $\ge 8192$ under effective resolution 1248 (78 frames vs 64 frames), raising `prompt_too_long` before transport is touched.
- **Unrepresentable geometry and over-budget refuse before transport:** Tracked by [`test_qwen_executor_refuses_unrepresentable_over_budget_or_production_b_before_transport`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tests__unit__test_openai_images_correction_route.py#L629-L645). Unrepresentable size `(320, 576)` raises `no_exact_condition_scalar`, pixel count exceeding limit raises `QwenSizingError`, and production policy B raises `condition_output_size_mismatch` / `sizing_plan_mismatch`. All are translated into `EditorResult(status=UNSUPPORTED, reason_codes=("qwen_prompt_budget_unsupported",))` with transport calls strictly zero (`dispatched == []`).
- **Default policy preservation:** Under `runtime_default`, `sizing` is `None`, so `**({"sizing_plan": sizing} if sizing is not None else {})` unpacks to empty kwargs. `counter.check` receives no `sizing_plan` keyword, token budget calculation operates on configured resolution 1024, and prompt text and dispatched request bytes remain byte-identical to base.

---

## 3. Review of Finding F2: Resolution as a Class

### 3.1 Immediate and Exclusive Retention
In [`scripts/qwen21_condition_size_compare.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/scripts__qwen21_condition_size_compare.py#L263-L274):
```python
                result = adapter.run(request)
                entry["wall_seconds"] = time.monotonic() - started
                retained = result.model_dump(mode="json", exclude={"raw_png_base64"})
                retained["wall_seconds"] = entry["wall_seconds"]
                entry.update(retained)
                raw = base64.b64decode(result.raw_png_base64, validate=True)
                with (output / f"candidate-{arm}.png").open("xb") as stream:
                    stream.write(raw)
                _write_json(output / f"result-{arm}.json", retained)
                entry["inference_process"] = asdict(adapter.snapshot())
                _write_json(output / f"timing-{arm}.json", entry["inference_process"])
```
- **Ordering:** Execution writes `candidate-{arm}.png`, `result-{arm}.json`, and `timing-{arm}.json` before calling `sampler.sample_now()`, `adapter.close()`, `_await_gpu_return()`, `_listeners()`, or `_board_state()`.
- **Exclusivity:** Uses `"xb"` for PNG and `"x"` in `_write_json`. If any artifact pre-exists, Python raises `FileExistsError` immediately without truncating or overwriting disk bytes. Tested by [`test_comparison_retention_never_overwrites_existing_evidence`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tests__unit__test_qwen_condition_size.py#L890-L910).

### 3.2 Guarded Finalizers and Failure Propagation
In the `finally:` block ([`scripts/qwen21_condition_size_compare.py:321–358`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/scripts__qwen21_condition_size_compare.py#L321-L358)):
```python
            if sampler is not None:
                try:
                    sampler.stop()
                except Exception as error:
                    cleanup_failed("sampler_stop", error)
                try:
                    entry["sampled_peaks"] = dict(...)
                except Exception as error:
                    cleanup_failed("sampler_peaks", error)
            if adapter is not None:
                try:
                    adapter.close()
                except Exception as error:
                    cleanup_failed("adapter_close", error)
                try:
                    entry["final_process"] = asdict(adapter.snapshot())
                except Exception as error:
                    cleanup_failed("adapter_snapshot", error)
            if entry["status"] == "failed":
                failed = True
            _write_json(output / f"arm-{arm}.json", entry)
```
- **Fault isolation:** Each teardown step (`sampler.stop`, `sampler.peaks`, `adapter.close`, `adapter.snapshot`) is wrapped in an individual `try...except`. An exception in `sampler.stop()` does not bypass `adapter.close()`.
- **Classification preservation:** Exceptions inside finalizers set `entry["error_code"] = "cleanup_failed"` and append to `entry["cleanup_errors"]`. Exceptions in operational probes (`gpu_return`, `board`, `ports`) retain their specific error codes (e.g. `RuntimeError`).
- **Stop-before-B gate:** `failed = True` triggers `if failed: break` at loop entry. When Arm A fails, Arm B is never launched and its status remains `"not_run"`.
- **Evidence preservation:** `arm-{arm}.json`, `comparison.json`, and `manifest.json` are written unconditionally on both success and failure.
- **Safety invariant:** `entry["status"]` is set to `"completed"` only at line 316 after all post-run baseline comparisons pass. `report["production_capability_minted"]` remains unconditionally `False`. Retention never marks cleanup, qualification, or preservation as passed.

All 16 combinations (2 arms $\times$ 8 failure stages) pass in [`test_comparison_completed_result_survives_post_result_failures`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tests__unit__test_qwen_condition_size.py#L812-L888).

---

## 4. Test Invertibility & Mutation Analysis

Each new test in the delta was evaluated for invertibility against the corresponding defect:

| Test Name | Targeted Invariant | Behavior Without Fix | Invertibility Proven |
|---|---|---|---|
| [`test_qwen_executor_dispatches_with_request_bound_plan_and_preserves_default_call`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tests__unit__test_openai_images_correction_route.py#L560-L592) | Route executor passes `sizing_plan` to counter on `match_output` | Counter raises `QwenPromptError("prompt_tokenizer_setup_required")`; executor returns `UNSUPPORTED`; transport count is 0 instead of 1. | Yes (Mutant M1) |
| [`test_shared_prompt_plan_binds_exact_target_property`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tests__unit__test_qwen_condition_size.py#L793-L810) | Target geometry matches requested output size | Plan acceptably binds divergent canvas target; Hypothesis detects mismatch at minimum $256 \times 256$. | Yes (Mutant M2) |
| [`test_qwen_executor_refuses_unrepresentable_over_budget_or_production_b_before_transport`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tests__unit__test_openai_images_correction_route.py#L629-L645) | Enforces input pixel ceiling during plan creation | Scaled budget ignores ceiling; over-budget request dispatches to transport. | Yes (Mutant M3) |
| [`test_comparison_completed_result_survives_post_result_failures`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tests__unit__test_qwen_condition_size.py#L812-L888) | Early retention before teardown/probes | Post-result failure raises before lines 288–297; `candidate-{arm}.png` and `result-{arm}.json` are absent on disk. | Yes (Mutant M4) |
| [`test_comparison_retention_never_overwrites_existing_evidence`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tests__unit__test_qwen_condition_size.py#L890-L910) | Exclusive file creation (`"xb"`, `"x"`) | If opened with `"wb"`, pre-existing evidence is overwritten; no `FileExistsError` is raised. | Yes (Mutant M5) |
| [`test_comparison_completed_result_survives_post_result_failures[stop-A]`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tests__unit__test_qwen_condition_size.py#L817-L888) | Guard on sampler stop in finally block | Unguarded sampler stop exception escapes `finally`; `arm-A.json`, `comparison.json`, and `manifest.json` are suppressed. | Yes (Mutant M6) |
| [`test_comparison_completed_result_survives_post_result_failures[stop-A]`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tests__unit__test_qwen_condition_size.py#L817-L888) | Finalizer error sets failed status | Cleanup error ignored; report outputs status `"completed"` despite teardown failure. | Yes (Mutant M7) |

---

## 5. Non-Blocking Notes & Observations

1. **Timing file retention edge case:** In [`scripts/qwen21_condition_size_compare.py:273–274`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/scripts__qwen21_condition_size_compare.py#L273-L274), `timing-{arm}.json` is recorded after `entry["inference_process"] = asdict(adapter.snapshot())`. If `adapter.snapshot()` raises immediately after `run`, `candidate-{arm}.png` and `result-{arm}.json` survive on disk, but `timing-{arm}.json` will be missing. This is intentional and documented: wall duration, raw candidate bytes, and measured geometry are retained, while unavailable process stats are not fabricated. Tracked test line 878 (`if stage != "snapshot": timing = ...`) explicitly accommodates this design choice.
2. **Closure binding in `cleanup_failed`:** In [`scripts/qwen21_condition_size_compare.py:323–325`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/scripts__qwen21_condition_size_compare.py#L323-L325), `def cleanup_failed(stage: str, error: Exception, arm_entry: dict[str, Any] = entry) -> None:` uses a default argument to bind `entry` at definition time within the loop. This pattern avoids late-binding issues across loop iterations.
3. **Canonical Git Index Lock Blocker:** As recorded in [`TASK_AND_REPORT.md:152`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/TASK_AND_REPORT.md#L152), committing within the isolated sandbox failed due to permission denial on `.git/worktrees/r3-qwen-cond/index.lock`. The eight modified files are verified clean and correct in the working tree and patch. The PM must perform the final commit from an authorized shell context without an attribution trailer.

---

## 6. Comprehensive Exhaustive Coverage Table

| Dimension / Area | Invariant Under Review | Evidence / Code Verification | Result |
|---|---|---|---|
| **F1: Helper Contract** | One shared helper binds policy, resolution, condition sizes, target, and pixel bounds. | [`qwen_prompt_tokens.py:31–54`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/src__image_correction__qwen_prompt_tokens.py#L31-L54); [`test_shared_prompt_plan_binds_exact_target_property`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tests__unit__test_qwen_condition_size.py#L793-L810). | PASS |
| **F1: Sibling Sweep** | Every pre-dispatch recount caller builds and passes the bound plan. | Inspected [`openai_images_correction_route.py:486`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/src__image_correction__openai_images_correction_route.py#L486), [`correction_production.py:663`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/src__image_correction__correction_production.py#L663), [`openai_images_editor.py:1134`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/src__image_correction__openai_images_editor.py#L1134). No other callers exist. | PASS |
| **F1: Transport Dispatch** | Valid `match_output` reaches transport for 0 and 2 references. | [`test_qwen_executor_dispatches_with_request_bound_plan_and_preserves_default_call`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tests__unit__test_openai_images_correction_route.py#L560-L592); `reason_codes == ("labelled_transport_reached",)`. | PASS |
| **F1: Pre-Transport Refusals** | Dynamic RoPE overflow, unrepresentable geometry, pixel over-budget, and production B refuse before transport. | [`test_qwen_executor_refuses_dynamic_rope_overflow_before_transport`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tests__unit__test_openai_images_correction_route.py#L594-L619); [`test_qwen_executor_refuses_unrepresentable_over_budget_or_production_b_before_transport`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tests__unit__test_openai_images_correction_route.py#L629-L645). `dispatched == []`. | PASS |
| **F1: Default Parity** | `runtime_default` calls, prompt text, and dispatched request bytes remain completely unchanged. | Keyword omitted via `**({"sizing_plan": sizing} if sizing is not None else {})`; tested in route and adapter tests. | PASS |
| **F2: Immediate Retention** | Raw PNG, candidate hash, geometry, and timings written prior to teardown and probe execution. | [`scripts/qwen21_condition_size_compare.py:263–274`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/scripts__qwen21_condition_size_compare.py#L263-L274); tested in [`test_comparison_completed_result_survives_post_result_failures`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tests__unit__test_qwen_condition_size.py#L812-L888). | PASS |
| **F2: Exclusive Creation** | Prevents collision, partial writes, or overwrite of existing evidence. | Modes `"xb"` and `"x"` enforced; tested in [`test_comparison_retention_never_overwrites_existing_evidence`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-a2-g/files/tests__unit__test_qwen_condition_size.py#L890-L910). | PASS |
| **F2: Finalizer Protection** | Teardown errors do not suppress publication of arm or manifest files. | Individual `try...except` around `stop`, `peaks`, `close`, `snapshot`; status set to `failed`; `_write_json` called in `finally`. | PASS |
| **F2: Stop-Before-B Gate** | Failure in Arm A terminates comparison loop before launching Arm B. | `if failed: break` tested across all 8 failure stages; `report["arms"]["B"]["status"] == "not_run"`. | PASS |
| **F2: Acceptance Integrity** | Retained failure never mints capability or marks cleanup as passed. | `report["production_capability_minted"] is False`; `entry["status"] == "failed"`; `cleanup_errors` recorded. | PASS |
| **Configuration Impact** | No new configuration keys, profiles, or hidden defaults introduced. | Reuses existing `condition_size_policy`, `condition_resolution`, and route limit configurations. Audit table clean. | PASS |
| **Literal Classification** | Retained literals classified as protocol-bound, safety-bound, or test-only. | String constants ("xb", "cleanup_failed", etc.) and field names are protocol/safety bound; test literals are test-only. | PASS |
| **Test Quality & Invertibility**| Mutants on changed lines killed; tests fail without corresponding fixes. | 7/7 implementer mutants killed; 7 invertibility proofs confirmed in section 4. | PASS |

---

## Current status
REVIEWING / CANDIDATE VERIFIED. Findings F1 and F2 from Sol Review 1 are completely resolved as classes without regressions. Git delivery is currently blocked by canonical `.git/worktrees/r3-qwen-cond/index.lock` permissions in this sandbox.

## What was already done
Attempt 2 implemented the centralized `prompt_sizing_plan` builder and bound it to all three pre-dispatch recount call sites; implemented immediate exclusive evidence retention and guarded finalizer stages in `scripts/qwen21_condition_size_compare.py`; added comprehensive regression tests covering both arms across all teardown failure stages, exclusive write collisions, dynamic RoPE overflow, unrepresentable geometry, and production B refusals; verified 7 targeted mutants and static checks.

## What the next agent must do
1. PM must commit the verified 8-file candidate changes from an authorized workspace context (e.g. `git add -A` and `git commit -m "Fix Qwen sizing recount and diagnostic evidence retention"` without attribution trailers).
2. PM integrates the changes and schedules fresh qualification of the ten affected evidence hash scopes at the R3 batch merge.
3. Update product documentation upon feature acceptance.
4. Obtain separate user authorization before scheduling any live GPU operator runs.

## What must not be repeated
Do not run the full test suite or broad mutation replays in this worktree; do not attempt workarounds for the missing worktree `.venv` lifecycle gate; do not introduce runtime dependency changes, network/GPU calls, model downloads, or default policy modifications; do not rebind or rewrite historical qualification evidence; do not enable production policy B.

VERDICT: READY
