> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Review Report: R3-INT-PREEXIST Attempt 1

- **Reviewer:** Second Independent Reviewer (Gemini, effort high)
- **Target:** R3-INT-PREEXIST Attempt 1 on integration branch `r3-int-preexist-20261010` (INT commit `ac07c7cb`)
- **Main Objective:** Fully automatic, no false passes. Rigorous audit of relaxed evidence-validation path, parser strictness, and test repairs.
- **Verdict:** **FAIL**

---

## Executive Summary

The changes in R3-INT-PREEXIST Attempt 1 resolve 39 of 42 pre-existing failures across groups 1, 3, and 4, and implement the Turn 2 fix for Group 2 (B3 qualifier report parsing for FLUX listeners). The architectural core of the Turn 2 fix is sound in design: Pydantic v2 `ValidationInfo.context` is strictly call-scoped, preventing leakage across threads, async tasks, or global state; the parsed listener object is purely local to report validation and cannot instantiate runtime editors or advertise capabilities; and byte fidelity is preserved.

However, the change **FAILS** the gate due to two blocking **P2** findings that violate explicit non-negotiable repository gates:
1. **Configuration Audit Gate Violation (P2, Finding F1):** Production dictionary `_RECEIPT_OPTIONAL_VALUES` introduced in [src/image_correction/wp8_live_io.py:328](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/src/image_correction/wp8_live_io.py#L328-L332) embeds 3 protocol field names and 7 wire enum literals (`"semantic"`, `"pixel_exact"`, `"request"`, `"deployment_default"`, `"automatic"`, `"always_review"`, `"policy_selectable"`). The Turn 2 Configuration Audit table in [tasks/R3_INT_PREEXIST_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/tasks/R3_INT_PREEXIST_TASK.md#L175-L181) completely omitted this structure and audited only `EDIT_EVIDENCE_PROJECTION_CONTEXT`. AGENTS.md Rule 5 explicitly states: *"A missing row, ignored setting, hidden material default or unclassified literal fails the task; it is not follow-up cleanup."*
2. **False Mutant Kill & Untested Present Policy Validation (P2, Finding F2):** [tasks/R3_INT_PREEXIST_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/tasks/R3_INT_PREEXIST_TASK.md#L203) claims Mutant M8 (*"config: after-validator skips whenever the context is set"*) was killed by [tests/unit/test_config.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/tests/unit/test_config.py). In reality, both new tests in `test_config.py` validate a projection where `images_generations` and `flux_global_edit` are `None`. Under Mutant M8 (`if info.context == EDIT_EVIDENCE_PROJECTION_CONTEXT: return self`), both tests return `self` and pass. M8 **survives** `test_config.py`. As a result, the requirement that a present policy continues to be cross-validated under `EDIT_EVIDENCE_PROJECTION_CONTEXT` is untested.

---

## Detailed Review Dimensions

### Dimension (a): Context Leakage
**Target:** Prove or break that `EDIT_EVIDENCE_PROJECTION_CONTEXT` cannot leak beyond its single parse site (context variables, exceptions, nesting, threads, async, re-entrancy).
- **Primary Source Evidence:** [src/image_correction/config.py:1940, 2116, 2211](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/src/image_correction/config.py#L1940-L2213), [src/image_correction/images_edit_served_evidence.py:758-763](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/src/image_correction/images_edit_served_evidence.py#L758-L763), [src/image_correction/json_depth.py:92-98](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/src/image_correction/json_depth.py#L92-L98).
- **Mechanism:** `EDIT_EVIDENCE_PROJECTION_CONTEXT` is passed as a keyword argument into `validate_json_bounded(LocalEditorSettings, ..., context=EDIT_EVIDENCE_PROJECTION_CONTEXT)`. `validate_json_bounded` invokes `LocalEditorSettings.model_validate_json(data, **kwargs)`.
- **Scope & Isolation:** In Pydantic v2, `context` is passed down the C-level validation tree (`pydantic-core`) to `ValidationInfo.context` strictly for that invocation frame. It is not stored in a `contextvars.ContextVar`, `threading.local()`, module-level state, or class attribute.
- **Exception Unwinding:** Any exception (`TypeError`, `ValueError`, `ValidationError`) terminates the frame and unwinds cleanly. No context persists.
- **Nesting:** Sub-models inside `LocalEditorSettings` (e.g., `ManagedImagesEditSettings`) do not inspect `info.context`.
- **Concurrent & Async Safety:** Concurrent threads or coroutines running validation without `context` have `info.context is None`. Normal YAML loading via `load_runtime_settings()` never supplies `context`, ensuring complete isolation.
- **Verdict on Dimension (a):** **PROVEN SAFE.** No leakage possible.

---

### Dimension (b): Projection Execution & Capability Guard
**Target:** Prove or break that a projection parsed under `EDIT_EVIDENCE_PROJECTION_CONTEXT` can never build or run an editor or advertise a capability.
- **Primary Source Evidence:** [src/image_correction/images_edit_served_evidence.py:758-781, 843, 1045-1048](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/src/image_correction/images_edit_served_evidence.py#L758-L1048), [src/image_correction/external_openai_services.py:279-289, 335](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/src/image_correction/external_openai_services.py#L279-L335), [src/image_correction/editor_service.py:928-975](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/src/image_correction/editor_service.py#L928-L975).
- **Execution Lifecycle:**
  1. `validate_loopback_external_served_report` parses `listener` solely to pass it into `validate_served_report`.
  2. `validate_served_report` checks that recorded listener attributes match the current profile and evidence (budget, concurrency mode, base URL, package identity, capacity limits).
  3. `validate_served_report` returns `report: dict[str, Any]`. The `listener` instance is local and discarded when `validate_loopback_external_served_report` returns.
  4. In `external_openai_services.py:279-289`, `validate_loopback_external_served_report` is called for external B3 bindings where `listener = managed_listener_for(...)` is `None`. The returned report is verified, and `served_by_managed_flux_listener` is evaluated using `listener` (which remains `None`).
  5. The external route executor (`OpenAIImagesCorrectionRouteExecutor`) communicates exclusively via outbound HTTP/TLS to the external server; it never instantiates a local backend pipeline.
- **Runtime Editor Creation Guard:**
  - Real local editor services are created via `editor_service_from_settings(resolved)` or `managed_service_server.py:serve_editor_service`. Both require `resolved.settings.editor.local`, loaded strictly from disk YAML via `load_runtime_settings()`, where full validation applies.
  - Parsed projections have `images_generations is None` and `flux_global_edit is None`. If `create_editor_app` were ever called with such an instance, lines 1894 and 1573 ensure generation routes and global edit handlers are never mounted.
- **Verdict on Dimension (b):** **PROVEN SAFE.** Projections cannot instantiate runtime pipelines or advertise unearned capabilities.

---

### Dimension (c): Validation Strictness & Present Policy Validation
**Target:** Prove or break that every other field remains required and validated, and a present policy is still validated under the projection context.
- **Primary Source Evidence:** [src/image_correction/config.py:2116-2127, 2211-2220](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/src/image_correction/config.py#L2116-L2220), [tests/unit/test_config.py:327-353](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/tests/unit/test_config.py#L327-L353).
- **Before-Validator Strictness:**
  - `require_explicit_profile` computes `missing = set(cls.model_fields).difference(value) - _LOCAL_EDITOR_OPTIONAL_KEYS - EDIT_EVIDENCE_EXCLUDED_POLICIES`.
  - If any non-excluded, non-optional field (such as `dtype`, `backend`, `device`, `weights_variant`) is missing, it raises `ValueError("local editor profile must declare every setting explicitly")`. Verified by `test_recorded_flux_listener_projection_still_requires_every_other_setting`.
- **After-Validator Policy Check:**
  - `validate_generation_listener` checks: `if info.context == EDIT_EVIDENCE_PROJECTION_CONTEXT and gen is None and global_edit is None: return self`.
  - If `gen is not None` or `global_edit is not None`, the condition is `False`, and execution falls through to line 2214: `if managed_flux and (not isinstance(gen, FluxGenerationSettings) or global_edit is None): raise ValueError(...)`.
- **Gap / Defect:**
  - Although the code logic in `config.py:2211` is structurally correct, it is **untested** under `EDIT_EVIDENCE_PROJECTION_CONTEXT`.
  - The developer claimed Mutant M8 was killed, but M8 survives because neither test in `test_config.py` provides a projection containing an active policy. See **Finding F2**.
- **Verdict on Dimension (c):** **PARTIALLY PROVEN IN CODE, BUT GATE-BLOCKED BY UNTESTED BRANCH AND SURVIVING MUTANT M8.**

---

### Dimension (d): Fidelity, Sibling Call Sites, wp8 Parser, Doubles, Refusals, Scopes

#### 1. Evidence Byte Fidelity & Absent Policies
- `EDIT_EVIDENCE_EXCLUDED_POLICIES` (`{"images_generations", "flux_global_edit", "reference_generation"}`) are defaulted to `None` with `exclude_if=lambda v: v is None`.
- When parsed from a projection, they retain their default `None` and are not defaulted or mutated.
- `parsed.edit_evidence_projection() == projection` round-trips with zero byte/key drift.

#### 2. Sibling Call Sites Sweep
- Audited all uses of `validate_json_bounded` and `model_validate_json` for `LocalEditorSettings`.
- `validate_loopback_external_served_report` at [src/image_correction/images_edit_served_evidence.py:759](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/src/image_correction/images_edit_served_evidence.py#L759) is the sole production site parsing `LocalEditorSettings` from JSON.
- No other configuration model has an `edit_evidence_projection` method or references `EDIT_EVIDENCE_PROJECTION_CONTEXT`.

#### 3. wp8 Live I/O Receipt Parser Strictness
- Primary Source: [src/image_correction/wp8_live_io.py:324-365](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/src/image_correction/wp8_live_io.py#L324-L365).
- Strictly enforces:
  1. `keys >= _RECEIPT_KEYS`: All 7 required keys must be present.
  2. `keys <= _RECEIPT_KEYS | _RECEIPT_OPTIONAL_VALUES.keys()`: Any key outside the 7 required plus the 3 optional keys raises `WP8LiveError("job receipt fields differ from the protocol")`.
  3. Value types and sets: Each present optional field must be a `str` within its designated frozenset. Non-string types (e.g. `int`) and unapproved string values (e.g. `"manual"`) raise `WP8LiveError(f"job receipt {name} is invalid")`.
- Covered by unit tests in [tests/unit/test_wp8_live_io.py:73-77, 607-650](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/tests/unit/test_wp8_live_io.py#L73-L650).
- Gate Failure: Omitted from Configuration Audit table. See **Finding F1**.

#### 4. Stale-Double Fixes Truthfulness
- `test_qwen_condition_size.py`: Adding `test_qwen_condition_size.py` to `tests/conftest.py::labelled_precision_unit_ownership` and resetting `resources._TF32_OWNER = None` in `ProcessDouble.close` accurately models process separation without masking production precision ownership. `model_dump(mode="json")` serialization matches production JSON handling of nested Pydantic models.
- `test_r3_semantic_attestation.py`: Production enforces that an automatic profile refuses a reviewed placement fork (`AUTOMATIC_REVIEWED_FORK_UNAVAILABLE`). The test was updated to assert the refusal, its causal code, and the fail-closed job state `failed/placement_fork_failed`. This aligns with production safety and does not conceal failures.

#### 5. Specific B3 Refusal Causes
- [tests/unit/test_b3_tls_qualifier.py:950-960, 1040-1044](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/tests/unit/test_b3_tls_qualifier.py#L950-L1044) maps each mutation to its exact expected cause in `REFUSAL_CAUSES`.
- `assert REFUSAL_CAUSES[change] in str(refused.value.__cause__)` ensures that blanket refusals fail. Each tampering test asserts its specific producer-identity or listener cause.

#### 6. Hash Scopes Integrity
- [tests/unit/test_evidence_hash_scopes.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/tests/unit/test_evidence_hash_scopes.py) is completely untouched (0 lines changed in `notes/stat.txt` and `notes/delta.diff`).

#### 7. Mutants Verification (Decision 110)
- **M1-M4 (wp8):** Killed by `test_wp8_live_io.py`.
- **M5-M7, M9, M10:** Killed by `test_config.py` and `test_b3_tls_qualifier.py`.
- **M8 (config after-validator skip):** **SURVIVED / FALSE KILL.** See **Finding F2**.

#### 8. Documentation Truthfulness
- The completion report in [tasks/R3_INT_PREEXIST_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/tasks/R3_INT_PREEXIST_TASK.md) truthfully records root causes, scope changes, and flake observations.
- However, it inaccurately claims M8 was killed, and omits `_RECEIPT_OPTIONAL_VALUES` from the Turn 2 Configuration Audit table.

---

## Findings Table

| ID | Severity | File:Line | Concrete Input | Observed vs Expected | Minimal Fix | Reproduced or Reasoned | Bug Class & Sibling Forms Checked |
|---|---|---|---|---|---|---|---|
| **F1** | **P2** | [src/image_correction/wp8_live_io.py:328-332](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/src/image_correction/wp8_live_io.py#L328-L332) | `_RECEIPT_OPTIONAL_VALUES` wire dict containing 3 field names and 7 enum literals (`"effective_preservation_mode"`, `"preservation_mode_source"`, `"candidate_review_mode"`, `"semantic"`, `"pixel_exact"`, `"request"`, `"deployment_default"`, `"automatic"`, `"always_review"`, `"policy_selectable"`) | **Observed:** [tasks/R3_INT_PREEXIST_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/tasks/R3_INT_PREEXIST_TASK.md#L175-L181) audits only `EDIT_EVIDENCE_PROJECTION_CONTEXT`. `_RECEIPT_OPTIONAL_VALUES` was omitted from the Configuration Audit table.<br>**Expected:** AGENTS.md Rule 5 non-negotiable gate requires every literal in changed paths to be classified (`protocol-bound`) with validation and tests in the Configuration audit table. | Add `_RECEIPT_OPTIONAL_VALUES` to the Configuration audit table in `tasks/R3_INT_PREEXIST_TASK.md`, classifying it as `protocol-bound` and citing `test_parity_constants_equal_the_server_code` and `test_job_receipt_parser_accepts_the_optional_mode_fields`. | Reproduced by comparing `src/image_correction/wp8_live_io.py` against `tasks/R3_INT_PREEXIST_TASK.md:175-181`. | Missing Configuration Audit row / unclassified literals. Checked all modified files. |
| **F2** | **P2** | [src/image_correction/config.py:2211](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/src/image_correction/config.py#L2211) & [tests/unit/test_config.py:327-353](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/tests/unit/test_config.py#L327-L353) | `LocalEditorSettings.model_validate(projection, context=EDIT_EVIDENCE_PROJECTION_CONTEXT)` where `images_generations` is present but `flux_global_edit` is missing. | **Observed:** [tasks/R3_INT_PREEXIST_TASK.md:203](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/tasks/R3_INT_PREEXIST_TASK.md#L203) reports Mutant M8 (*"config: after-validator skips whenever the context is set"*) killed by `test_config.py`. In reality, both tests in `test_config.py` pass a projection where both policies are `None`. Mutant M8 returns `self` and passes both tests; M8 survives.<br>**Expected:** Mutant M8 must be killed by a test asserting that if a policy is present under `EDIT_EVIDENCE_PROJECTION_CONTEXT`, cross-validation executes and refuses incomplete policies. | Add a test in `tests/unit/test_config.py` validating a projection with `images_generations` present but `flux_global_edit` absent under `context=EDIT_EVIDENCE_PROJECTION_CONTEXT`, asserting `ValueError("managed FLUX requires explicit FLUX generation and global edit objects")`. Update mutant ledger. | Reasoned and proven by code inspection of `config.py:2211`, `test_config.py:327-353`, and `tasks/R3_INT_PREEXIST_TASK.md:203`. | False mutant kill / untested conditional branch. Checked all 10 mutants. |
| **F3** | **P3** | [tasks/R3_INT_PREEXIST_TASK.md:207-210](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/tasks/R3_INT_PREEXIST_TASK.md#L207-L210) | Concurrent execution of `test_b3_tls_qualifier.py` under heavy system load. | **Observed:** 2 Qwen-route failures observed once under concurrent test load in Turn 1, passing cleanly across 3 sequential runs (84 passed each). Attributed to transient contention.<br>**Expected:** Advisory note: ensure test runner does not overload ephemeral ports / temporary TLS file directories during parallel execution. | Operational advisory only. No code change required. | Reasoned from documented execution notes. | Concurrency / contention sensitivity in test fixture setup. |

---

### Named Wrong Result Blocks for P2 Findings

#### Named Wrong Result for Finding F1 (Configuration Audit Gate Violation)
- **Named Wrong Result:** AGENTS.md Rule 5 non-negotiable release gate failure. Production code in `src/image_correction/wp8_live_io.py:328-332` defines 3 wire field names and 7 wire enum literals that are unclassified in the task handoff. Under the repository rules, unclassified literals in changed paths fail the task unconditionally; proceeding without auditing them creates an unverified configuration drift risk and sets a false-pass precedent.

#### Named Wrong Result for Finding F2 (False Mutant Kill & Untested Present Policy Validation)
- **Named Wrong Result:** Under `info.context == EDIT_EVIDENCE_PROJECTION_CONTEXT`, if a client or caller provides an invalid or tampered policy dictionary (e.g. a FLUX listener declaring `images_generations` but omitting `flux_global_edit`), mutant M8 bypasses cross-validation completely undetected. The test suite fails to prove that the after-validator actually enforces policy invariants when policies are present under the projection context.

---

## Coverage Table

| Component / Test File | Tests / Target Scope | Status | Evidence / Notes |
|---|---|---|---|
| **Group 1: Qwen Condition Size** | `tests/unit/test_qwen_condition_size.py` (37 tests) | **PASSED** | Fixed by adding module to `tests/conftest.py::labelled_precision_unit_ownership`, clearing `resources._TF32_OWNER` in `ProcessDouble.close`, and using `model_dump(mode="json")` for nested `execution_precision`. 120 total passed. |
| **Group 2: B3 TLS Qualifier** | `tests/unit/test_b3_tls_qualifier.py` (3 tests) | **PASSED** | Fixed in Turn 2 via `EDIT_EVIDENCE_PROJECTION_CONTEXT`. All 3 previous failures pass. Refusal test enforces specific `REFUSAL_CAUSES`. 84 total passed. |
| **Group 3: R3 Semantic Attestation** | `tests/unit/test_r3_semantic_attestation.py` (1 test) | **PASSED** | `test_r3_automatic_review_mode_never_completes_a_placement_child` updated to assert production refusal `AUTOMATIC_REVIEWED_FORK_UNAVAILABLE` and failed child state. 244 total passed. |
| **Group 4: WP8 Live I/O** | `tests/unit/test_wp8_live_io.py` (1 test) | **PASSED** | `test_parity_constants_equal_the_server_code` updated to match `_RECEIPT_KEYS | _RECEIPT_OPTIONAL_VALUES.keys()`. New tests cover optional modes and refusal of invalid types/values. 110 total passed. |
| **Config Projection Parsing** | `tests/unit/test_config.py` | **PARTIAL** | New tests `test_recorded_flux_listener_projection_parses_only_in_projection_context` and `test_recorded_flux_listener_projection_still_requires_every_other_setting` pass, but present-policy cross-validation under context remains untested (Finding F2). |
| **Hash Scopes Module** | `tests/unit/test_evidence_hash_scopes.py` | **UNMODIFIED** | Unchanged and passing (82 passed). Scope boundaries strictly preserved. |
| **Code Formatting & Typing** | `ruff`, `mypy` | **PASSED** | Formatted and type-checked clean across all modified files. |

---

## Required Actions Before Merge

1. **Fix Finding F1:** Update [tasks/R3_INT_PREEXIST_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/tasks/R3_INT_PREEXIST_TASK.md) to include `_RECEIPT_OPTIONAL_VALUES` in the Turn 2 `Configuration audit` table as `protocol-bound`, documenting its validation in `parse_job_receipt` and tests in `test_wp8_live_io.py`.
2. **Fix Finding F2:** Add a unit test in [tests/unit/test_config.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/preexist-review-g/tests/unit/test_config.py) validating a projection with `images_generations` provided without `flux_global_edit` under `context=EDIT_EVIDENCE_PROJECTION_CONTEXT`, asserting `ValueError("managed FLUX requires explicit FLUX generation and global edit objects")`. Verify that Mutant M8 is genuinely killed by this test, and update the mutant audit entry in `tasks/R3_INT_PREEXIST_TASK.md`.
3. **Requalification:** PM to requalify touched scopes (`config.py`, `images_edit_served_evidence.py`) after code freeze as registered in the task handoff.
