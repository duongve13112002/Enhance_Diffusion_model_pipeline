> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Cross-Family Review Report: R3-A1 Integration Fixes (F2, F3, F4, F6)

- **Reviewer:** Gemini 3.8 Flash (High), fresh cross-family reviewer
- **Implementer:** GPT-6.1 Sol
- **Scope:** Delta `6be0760..2bd53bf` (Integration fixes F2, F3, F4, F6)
- **Files reviewed:** [TASK_AND_REPORT.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/TASK_AND_REPORT.md), [diff.patch](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/diff.patch), and post-change files under `files/`:
  - [`files/configs__README.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/configs__README.md)
  - [`files/src__image_correction__candidate_coordinator.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/src__image_correction__candidate_coordinator.py)
  - [`files/src__image_correction__correction_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/src__image_correction__correction_production.py)
  - [`files/src__image_correction__reference_prompt_compiler.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/src__image_correction__reference_prompt_compiler.py)
  - [`files/tests__unit__test_candidate_coordinator.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/tests__unit__test_candidate_coordinator.py)
  - [`files/tests__unit__test_correction_gate.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/tests__unit__test_correction_gate.py)
  - [`files/tests__unit__test_correction_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/tests__unit__test_correction_production.py)
  - [`files/tests__unit__test_flux_correction_prompt_budget.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/tests__unit__test_flux_correction_prompt_budget.py)
  - [`files/tasks__R3_A1_PROMPT_COMPILER_TASK.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/tasks__R3_A1_PROMPT_COMPILER_TASK.md)

---

## 1. Executive Summary

This review verified the R3-A1 integration delta (`6be0760..2bd53bf`) resolving findings F2, F3, F4, and F6. All checks were conducted via source inspection and code-path reasoning strictly within the provided workspace.

1. **F2 (Coordinator prompt evidence regression):** Verified. `test_candidate_editor_prompt_evidence_binds_the_sent_request` executes through the real `CandidateCoordinator.run_until_pause` pipeline with a recording editor spy. It verifies the persisted summary artifact in the store against the exact dispatch arguments (`sent_request`, `sent_instruction`) for Qwen, FLUX, and SDXL (asserting absence for V06). Persisted `text`, its `sha256`, and ordered `images` (with 1-based index and image bytes SHA-256) are strictly verified. Deleting `summary["editor_prompt"]` fails immediately with `KeyError`.
2. **F4 (Compiler error swallowing and precedence):** Verified. `ReferencePromptError` (a `ValueError` subclass) was previously caught and masked as a budget failure by callers. Every caller in `correction_production.py` (`_flux_route_budget_fits`, `_qwen_route_budget_fits`, `pre_review_check`, `register_reviewed_authorization`, `_import_reviewed_authorization`, `_candidate_flux_budget_fits`) now explicitly handles `ReferencePromptError` without conflating it with budget exhaustion:
   - Forwards `error.code` (protocol-bound string identifier).
   - Never leaks exception text or error messages into public outcome codes.
   - Preserves precedence: genuine budget exhaustion (`False` or `"qwen_prompt_budget_unsupported"`) takes precedence over compiler refusals.
   - Allows a later fitting route to succeed without premature abort.
   - Gate integration via `pre_review_check` preserves reason codes in `outcome.reason_codes`.
3. **F3 (Documentation & comment alignment):** Verified. [`configs/README.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/configs__README.md#L261-L267) accurately documents that `flux_reference_compact_v2` is required for reference FLUX bindings (v1 retired), `qwen_image_indexed_v1` is required for Qwen alongside explicit `reference_tag_style`, `flux_correction_compact_v1` is required for reference-free FLUX, and schema default `edit_instruction_v06` must be overridden. Coordinator comments in [`candidate_coordinator.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/src__image_correction__candidate_coordinator.py#L1474-L1476) and compiler docstring in [`reference_prompt_compiler.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/src__image_correction__reference_prompt_compiler.py#L457) accurately note that `SDXL_CLIP_V1` is recorded alongside indexed prompts, while V06 and `FLUX_CORRECTION_COMPACT_V1` retain their legacy unextended summary format.
4. **F6 (Literal classification audit):** Verified. All five literals added to the audit (`_ARTICLES`, `SDXL_CLIP_TEMPLATE_V1`, `REFERENCE_TAG_STYLES`, `ROUTE_PROMPT_IDS`, `RECORDED_PROMPT_IDS`) are classified as `protocol-bound`. Runtime tag-style is classified as `configurable`. The integration task audit classifies compiler codes as `protocol-bound`, control flow states as `safety-bound`, and test doubles as `test-only`. No unclassified literals remain.
5. **Delta Regression Analysis:** Verified. No regressions introduced in changed paths.

---

## 2. Bug Class Analysis and Detailed Verification

### F2: Candidate Coordinator Evidence Binding & Mutant Killing

- **Bug Class:** Missing regression test coverage for evidence binding (unbound persistence / evidence omission).
- **Files Inspected:**
  - [`files/src__image_correction__candidate_coordinator.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/src__image_correction__candidate_coordinator.py#L1472-L1478)
  - [`files/tests__unit__test_candidate_coordinator.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/tests__unit__test_candidate_coordinator.py#L253-L376)
- **Mechanism & Code Flow:**
  In [`candidate_coordinator.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/src__image_correction__candidate_coordinator.py#L1472-L1478), `_result_summary` builds the artifact payload:
  ```python
  prompt_record = None if compiled is None else editor_prompt_record(compiled)
  if prompt_record is not None:
      summary["editor_prompt"] = prompt_record
  ```
  `test_candidate_editor_prompt_evidence_binds_the_sent_request` sets up a test job, intercepts actual execution via `recording_editor(sent_request, instruction)`, and runs the full coordinator pass:
  ```python
  outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
  (record,) = store.candidates_for_job(job.job_id)
  summary = json.loads(store.read_artifact(record.result_artifact_id))
  ```
- **Assertions Verified:**
  1. For `v06`: `assert "editor_prompt" not in summary`.
  2. For `qwen`, `flux`, `sdxl`:
     - Line 365: `evidence = summary["editor_prompt"]` (accesses the dictionary key directly; if `summary["editor_prompt"]` was removed by a mutant, this raises `KeyError: 'editor_prompt'`).
     - Line 366: `assert evidence == editor_prompt_record(sent_instruction)`.
     - Line 367: `assert evidence["text"] == sent_instruction.text`.
     - Line 368: `assert evidence["sha256"] == hashlib.sha256(sent_instruction.text.encode()).hexdigest()`.
     - Lines 369–375: Checks ordered image hashes against actual sent images:
       ```python
       sent_images = (sent_request.source, *(item.image for item in sent_request.references))
       assert [item["index"] for item in evidence["images"]] == list(range(1, len(sent_images) + 1))
       assert [item["sha256"] for item in evidence["images"]] == [
           hashlib.sha256(image.data).hexdigest() for image in sent_images
       ]
       ```
- **Coverage Across Models:**
  - **Qwen:** 3 sent images (source + 2 references), indexes 1..3, tag style `qwen_angle`.
  - **FLUX:** 3 sent images (source + 2 references), indexes 1..3.
  - **SDXL:** 1 sent image (source only), index 1.
  - **V06:** Evidence key omitted, preserving pre-R3 schema stability.
- **Verdict on F2:** Complete and watertight.

---

### F4: Compiler Error Forwarding, Precedence, and Non-Leakage

- **Bug Class:** Exception subsumption (subclass conflation leading to misclassified failure codes).
- **Root Cause:** `ReferencePromptError` is a subclass of `ValueError` (`class ReferencePromptError(ValueError)` in [`reference_prompt_compiler.py:216`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/src__image_correction__reference_prompt_compiler.py#L216)). Callers wrapping prompt compilation in `except (TypeError, ValueError, ...)` caught `ReferencePromptError` and treated it as a prompt-token budget exhaustion (`return False`).

#### A. Route Budget Helpers (`_flux_route_budget_fits` and `_qwen_route_budget_fits`)
- In [`correction_production.py:633-636`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/src__image_correction__correction_production.py#L633-L636):
  ```python
  except ReferencePromptError:
      raise
  except (TypeError, ValueError, FluxPromptTokenizerError):
      return False
  ```
- In [`correction_production.py:685-688`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/src__image_correction__correction_production.py#L685-L688):
  ```python
  except ReferencePromptError:
      raise
  except (TypeError, ValueError, QwenPromptError):
      return False
  ```
  *Analysis:* `ReferencePromptError` is explicitly caught and re-raised before the generic `ValueError` catch block, allowing callers to capture the exact failure condition.

#### B. Pre-Review Gate (`pre_review_check`)
- In [`correction_production.py:366-419`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/src__image_correction__correction_production.py#L366-L419):
  ```python
  def pre_review_check(plan: AuditPlan, invocation: CorrectionGateInvocation) -> bool | str:
      input_refusal: InputRefusalCode | None = None
      budget_refused = False
      compiler_refusal: str | None = None
      for route_id in correction.candidate_policy.ordered_service_ids:
          if route_id not in flux_budget_routes and route_id not in qwen_budget_routes:
              return True
          try:
              ...
              if route_id in flux_budget_routes and _flux_route_budget_fits(...):
                  return True
              if route_id in qwen_budget_routes and _qwen_route_budget_fits(...):
                  return True
              budget_refused = True
          except CorrectionRuntimeError as error:
              if input_refusal is None:
                  input_refusal = ...
              continue
          except ReferencePromptError as error:
              if compiler_refusal is None:
                  compiler_refusal = error.code
              continue
          except (TypeError, ValueError, FluxPromptTokenizerError):
              budget_refused = True
              continue
      if compiler_refusal is not None and not budget_refused:
          return compiler_refusal
      if input_refusal is not None and not budget_refused:
          return input_refusal.value
      return "qwen_prompt_budget_unsupported" if qwen_budget_routes else False
  ```
  *Analysis:*
  1. *Later Fitting Route:* If Route 1 raises `ReferencePromptError` (recording `compiler_refusal`) and Route 2 fits, `_route_budget_fits` returns `True`, immediately returning `True`.
  2. *Budget Precedence:* If any route genuinely exhausts token budget (`_route_budget_fits` returns `False` or token counter fails with `ValueError`), `budget_refused = True`. When `budget_refused` is true, the checks `if compiler_refusal is not None and not budget_refused` and `if input_refusal is not None and not budget_refused` are skipped. It falls through to the existing budget refusal code (`"qwen_prompt_budget_unsupported"` or `False`).
  3. *Compiler Code Forwarding:* If no route had a budget refusal and at least one had a compiler refusal, `compiler_refusal` (containing `error.code`) is returned.
  4. *Input Refusal Precedence:* Compiler refusal takes precedence over `input_refusal`.

#### C. Registration and Import (`register_reviewed_authorization` and `_import_reviewed_authorization`)
- In [`correction_production.py:67-89`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/src__image_correction__correction_production.py#L67-L89) and [`:147-176`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/src__image_correction__correction_production.py#L578-L607):
  ```python
  except ReferencePromptError as error:
      raise CorrectionProductionError(error.code) from None
  ```
  *Analysis:* Both methods translate `ReferencePromptError` directly into `CorrectionProductionError(error.code)`.

#### D. Candidate Helper (`_candidate_flux_budget_fits`)
- In [`correction_production.py:720-747`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/src__image_correction__correction_production.py#L720-L747):
  ```python
  compiler_refusal: ReferencePromptError | None = None
  budget_refused = False
  for service_id in service_ids:
      if service_id not in routes:
          return True
      try:
          if _flux_route_budget_fits(...):
              return True
          budget_refused = True
      except ReferencePromptError as error:
          if compiler_refusal is None:
              compiler_refusal = error
      except Exception:
          budget_refused = True
          continue
  if compiler_refusal is not None and not budget_refused:
      raise compiler_refusal
  return False
  ```
  *Analysis:* Correctly prioritizes a fitting route (`return True`), then budget refusal (`return False`), and re-raises `compiler_refusal` only if no route suffered a budget refusal.

#### E. Gate Interaction (`RequirementAuditCoordinator`)
- In [`test_correction_gate.py:515-528`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/tests__unit__test_correction_gate.py#L515-L528), when `pre_review_check` returns a string code (`prompt_index_token_in_plan_text`, `reference_subject_missing`, etc.), the gate preserves it in `outcome.reason_codes == (compiler_code,)`. When `pre_review_check` returns `False`, gate defaults to `("flux_prompt_budget_unsupported",)`.

#### F. Information Leakage Check
- In all re-raise/translation points:
  - `raise CorrectionProductionError(error.code) from None`
  - `compiler_refusal = error.code`
- Neither `str(error)` nor `error.args[1]` (the descriptive error message) is ever placed into the public code position. Tests verify this by passing a distinct message (`"private test-owned compiler payload"`) and asserting `str(raised.value) == code`.

---

### F3: Documentation and Comment Alignment

- **Configs README:**
  [`files/configs__README.md:261-267`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/configs__README.md#L261-L267) updates the client-side route bindings:
  - `flux_reference_compact_v2` is required for FLUX Klein bindings with `max_reference_images >= 1`; v1 is retired for route bindings.
  - `qwen_image_indexed_v1` is required for every `qwen-image-2.1` binding with `reference_tag_style` (`qwen_angle` or `picture_n`).
  - `flux_correction_compact_v1` is required for reference-free FLUX bindings.
  - Explains that the schema default `edit_instruction_v06` must be explicitly overridden for these routes.
- **Coordinator Comment:**
  [`candidate_coordinator.py:1474-1476`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/src__image_correction__candidate_coordinator.py#L1474-L1476) and [`reference_prompt_compiler.py:457`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/src__image_correction__reference_prompt_compiler.py#L457):
  Accurately documents that `SDXL_CLIP_V1` is recorded alongside indexed prompts, while `EDIT_INSTRUCTION_V06` and `FLUX_CORRECTION_COMPACT_V1` are omitted from `editor_prompt` summaries to preserve earlier format hashes. Matches `RECORDED_PROMPT_IDS` in [`reference_prompt_compiler.py:78-81`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/src__image_correction__reference_prompt_compiler.py#L78-L81).

---

### F6: Configuration Audit Literal Classification

The delta adds 5 literal rows to the main task audit ([`TASK_AND_REPORT.md:263-267`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/TASK_AND_REPORT.md#L263-L267)):
1. `_ARTICLES` (`reference_prompt_compiler.py`): English article stripping -> `protocol-bound`.
2. `SDXL_CLIP_TEMPLATE_V1` (`local_editor.py`): Fixed text template bound by `template_sha256` -> `protocol-bound`.
3. `REFERENCE_TAG_STYLES` (`reference_prompt_compiler.py`): Supported wire conventions -> `protocol-bound`.
4. `ROUTE_PROMPT_IDS` (`reference_prompt_compiler.py`): Allowlist of prompt compilers -> `protocol-bound`.
5. `RECORDED_PROMPT_IDS` (`reference_prompt_compiler.py`): Set of prompt IDs recorded in summary evidence -> `protocol-bound`.

In addition:
- `OpenAIImagesEditConfig.reference_tag_style` classification is normalized from `configurable (derived)` to `configurable`.
- Integration fixes audit ([`TASK_AND_REPORT.md:590-595`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/TASK_AND_REPORT.md#L590-L595)) classifies compiler codes as `protocol-bound`, route aggregation outcomes as `safety-bound`, and test doubles as `test-only`.
All classifications conform to the six allowed classes in AGENTS.md §5.

---

## 3. Findings

### P0–P3 Findings
*None.* There are zero blocking findings (P0, P1, P2, or P3) within the delta or in its direct boundary interfaces.

### Non-blocking Notes (Suspicions / Style / Observations)

- **Note 1 (Exception broadness in candidate helper):**
  In [`src/image_correction/correction_production.py:742`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a1-delta-g/files/src__image_correction__correction_production.py#L742), `_candidate_flux_budget_fits` catches `except Exception:` and sets `budget_refused = True`. In contrast, `pre_review_check` catches `except (TypeError, ValueError, FluxPromptTokenizerError):` allowing unforeseen runtime programming bugs (e.g., `AttributeError`, `KeyError`) to bubble up. While preserving `except Exception:` maintains backward compatibility with the pre-delta helper implementation and ensures that unexpected errors safely default to `budget_refused = True`, narrowing this to known tokenizer/input errors in a future cleanup would align it with `pre_review_check`.
- **Note 2 (Residual `.ruff_cache` in worktree):**
  As documented in `TASK_AND_REPORT.md` (lines 603–604), automatic runner policy blocked the removal of 4 cache files (870 bytes) in `.ruff_cache`. This is an environment permissions artifact, does not pollute tracked repository files, and is properly documented for PM cleanup upon worktree integration.

---

## 4. Coverage Table

| Fix ID | Requirement / Invariant Checked | Modified Source File(s) | Test File(s) & Node(s) | Verification Result |
|---|---|---|---|---|
| **F2** | Persisted prompt text, SHA-256, and ordered image hashes bound to captured dispatch bytes for Qwen, FLUX, SDXL; absent for V06 | `candidate_coordinator.py` | `test_candidate_coordinator.py::test_candidate_editor_prompt_evidence_binds_the_sent_request` | **PASS**: All 4 projections verified; removal of `summary["editor_prompt"]` raises `KeyError` |
| **F4** | Route budget fit helpers re-raise `ReferencePromptError` rather than returning `False` | `correction_production.py` (`_flux_route_budget_fits`, `_qwen_route_budget_fits`) | `test_flux_correction_prompt_budget.py::test_reference_compile_failure_is_refused_at_check_a` | **PASS**: `prompt_index_token_in_plan_text` raised and caught |
| **F4** | Pre-review check forwards `ReferencePromptError.code`; preserves budget precedence; later fitting route succeeds | `correction_production.py` (`pre_review_check`) | `test_correction_production.py::test_pre_review_preserves_compiler_reason_without_reclassifying_a_budget` (24 cases) | **PASS**: Parametrized across `[flux, qwen]`, 3 codes, `[absent, compiler, budget, fits]` |
| **F4** | Registration & import translate `ReferencePromptError` to `CorrectionProductionError(code)` without leaking message | `correction_production.py` (`register_reviewed_authorization`, `_import_reviewed_authorization`) | `test_correction_production.py::test_compiler_refusal_surfaces_before_review_and_authorization` (6 cases) | **PASS**: Pre-review, registration, and import assert `raised.value == code`, not message |
| **F4** | Candidate helper preserves compiler reason and budget precedence | `correction_production.py` (`_candidate_flux_budget_fits`) | `test_flux_correction_prompt_budget.py::test_candidate_budget_helper_preserves_compiler_reason_and_budget_precedence` (4 cases) | **PASS**: `later in {absent, compiler}` raises error; `later == budget` returns False; `later == fits` returns True |
| **F4** | Gate outcome captures compiler reason code | `correction_gate.py` (contract) | `test_correction_gate.py::test_flux_prompt_budget_refuses_before_a_review_bundle_exists` (4 cases) | **PASS**: `outcome.reason_codes` matches compiler code or defaults to budget code |
| **F3** | Documentation reflects `flux_reference_compact_v2`, `qwen_image_indexed_v1`, `flux_correction_compact_v1`, and V06 override | `configs/README.md` | Inspection of lines 261–267 | **PASS**: Accurately reflects route constraints and retirement of v1 |
| **F3** | Coordinator and compiler comments match SDXL recording and V06/FLUX compact exclusion | `candidate_coordinator.py`, `reference_prompt_compiler.py` | Inspection of comment & docstrings | **PASS**: Matches `RECORDED_PROMPT_IDS` definition and coordinator summary packing |
| **F6** | Literal classifications complete across Main Task and Integration audits | `tasks/R3_A1_PROMPT_COMPILER_TASK.md`, `TASK_AND_REPORT.md` | Inspection of audit tables | **PASS**: All literals classified as `protocol-bound`, `configurable`, `safety-bound`, or `test-only` |

---

## Current status
Review complete. Delta `6be0760..2bd53bf` is verified correct, robust, and free of regressions.

## What was already done
1. Implementation of integration fixes F2, F3, F4, and F6 by GPT-6.1 Sol.
2. In-depth cross-family verification of dispatch byte binding, coordinator persistence, exception forwarding without leakage, budget precedence preservation, documentation accuracy, and configuration literal classifications by Gemini 3.8 Flash.

## What the next agent must do
1. Merge/integrate the working-tree changes into the parent integration branch.
2. Remove any retained scratch/temporary build caches (e.g. `.ruff_cache` files).
3. Requalify the documented hash scopes for R3 integration as outlined in `TASK_AND_REPORT.md` (gemini-reference, flux-http, qwen-http, served, capacity-one, qwen-base, qwen-service, flux-service, sdxl-base, sdxl-service, gemini_smoke).

## What must not be repeated
1. Do not replay the A1 research or re-run wide full-suite test batches.
2. Do not re-open closed findings F1/F1b (which remain tracked residuals for A3) or attempt to migrate local evaluation profiles outside the current scope.
3. Do not modify `ReferencePromptError` exception signatures or re-introduce generic exception swallowing in budget callers.

VERDICT: READY
