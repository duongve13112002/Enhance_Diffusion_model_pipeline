> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Cross-Family Single-Pass Review: R3-GEN-PLANNER Attempt 1

- **Target:** R3-GEN-PLANNER attempt 1 (`notes/brief.md`, `notes/task-file.md`, `src/planner-src.diff`, `src/planner-tests.diff`, `src/generation_planning.py`, `src/requirement_planner.py`).
- **Base Commit:** `7686879`.
- **Reviewer:** Gemini (cross-family single-pass independent review).
- **Date:** 2026-10-09.

---

## 1. Verdict

**PASS**

No P0, P1, or P2 blocking findings with concrete wrong results were detected. All five core checklist gates pass verification against primary code inspection, diff analysis, and tracked test matrices.

---

## 2. Findings Table

| ID | Severity | File:Line | Bug Class | Exact Input | Observed vs Expected | Minimal Fix | Status / Basis |
|---|---|---|---|---|---|---|---|
| F-01 | P3 | `src/generation_planning.py:25-38` | Contract / Scope Division | Caller invokes `is_trusted_generation_ledger(ledger)` on an arbitrary ledger not produced by `plan_generation_prompt` | **Observed:** Function evaluates `ledger.status is LedgerStatus.COMPLETE and ledger.coverage_verdict is CoverageVerdict.TRUSTED` without re-validating original prompt hash.<br>**Expected:** By design, prompt binding is enforced upon creation by `plan_generation_prompt` (lines 86-91), while `is_trusted_generation_ledger` serves strictly as the `ledger_untrusted` coverage gate. | None required for current architecture. If standalone ledger validation without prior `plan_generation_prompt` is ever needed, accept an optional `expected_prompt_sha256: str \| None = None`. | Reasoned (architectural observation; non-blocking) |
| F-02 | P3 | `src/requirement_planner.py:272-282` | Error Hierarchy Typing | `service.plan()` or `render_requirement_planner_prompt()` with `include_source_image=True` and `source_image=None` | **Observed:** Raises `PlannerSourceImageMissingError`, which subclasses `ValueError` with `.code = "planner_source_image_missing"`.<br>**Expected:** Specific error code `planner_source_image_missing`. Catching generic `ValueError` also catches this error. | None required; subclassing `ValueError` maintains compatibility with existing callers while exposing `.code`. | Reasoned (non-blocking) |
| F-03 | P3 | `notes/task-file.md:98` | Specification Refinement | Prompt containing Windows `\r\n` line breaks (`test_crlf_prompt_bytes_are_bound_unchanged`) | **Observed:** ATK-PLAN-PROT-03 proposal to normalize CRLF to LF in `PromptEnvelope` was rejected; raw bytes are bound unchanged.<br>**Expected:** Preserving exact byte identity and SHA-256 binding is correct per project invariants; mutating prompt bytes upon envelope creation would violate cryptographic binding. | None; justified rejection properly validated by `test_crlf_prompt_bytes_are_bound_unchanged`. | Reasoned (verified justification) |

*Note: In accordance with review rules, only P0-P2 findings with concrete wrong result blocks can block release; no P0-P2 defects were found.*

---

## 3. Detailed Audit Notes Against Checklist

### Check 1: Invariant Verification
> *Check that `include_source_image=True` without an image is refused before any provider call on every path in the diff, `include_source_image=False` never sends an image, and no silent text-only fallback occurs.*

1. **Service Admission Gate (`src/requirement_planner.py:453-455`):**
   ```python
   if self._include_source_image and invocation.source_image is None:
       raise PlannerSourceImageMissingError()
   ```
   - Executed **before** admission lock acquisition, queue counter increments (`_inflight`, `_admitted`), semaphore slot requests, and before the structured shortcut (`build_structured_requirement_ledger` at line 549).
   - If `include_source_image=True` and `invocation.source_image=None`, execution fails closed immediately. Concurrency counters are untouched (`test_service_refuses_include_source_image_without_image`).

2. **Render Gate (`src/requirement_planner.py:923-925`):**
   ```python
   if include_source_image and invocation.source_image is None:
       raise PlannerSourceImageMissingError()
   ```
   - Prevents rendering any planner prompt with `include_source_image=True` when `source_image` is absent, preventing silent degradation.

3. **Single Provider-Side Guard (`src/requirement_planner.py:226-240`):**
   ```python
   def require_prompt_source_image(
       invocation: RequirementPlanningInvocation, prompt: RenderedPlannerPrompt
   ) -> PlannerImage | None:
       if not prompt.include_source_image:
           return None
       if invocation.source_image is None:
           raise PlannerSourceImageMissingError()
       return invocation.source_image
   ```
   - When `prompt.include_source_image` is `False`: unconditionally returns `None`. No attribute of `invocation.source_image` is ever inspected or accessed.
   - When `prompt.include_source_image` is `True` and `invocation.source_image is None`: raises `PlannerSourceImageMissingError()`.

4. **Provider Implementations:**
   - **Qwen (`src/qwen_requirement_provider.py:234-249`):** `image = require_prompt_source_image(invocation, prompt)`. If `image is None`, `attachments = ()`. Sent to `client.request_inline_completion(images=attachments)`. Text-only requests send strictly zero attachments.
   - **Gemini Flash-Lite (`src/gemini_flash_lite_planner.py:62, 71-82, 102-105`):** `source = _validate_request(...)` uses `require_prompt_source_image`. If `source is None`, `parts` contains exclusively `types.Part.from_text(text=prompt.user_text)`. No image `Part` is appended.
   - **Claude (`src/claude_requirement_provider.py:19-21`):** `source = require_prompt_source_image(...)`. If `source is None`, `images = ()`. Only the text block is built.
   - **VLM Diagnostic (`src/vlm_diagnostic.py:377-386`):** Guarded via `require_prompt_source_image`. When `source is None`, `images = ()`.
   - **No Silent Fallback:** At no point does a missing image with `include_source_image=True` silently downgrade to text-only mode; all paths raise `PlannerSourceImageMissingError` (`code = "planner_source_image_missing"`).

---

### Check 2: Correction Requests with an Image Byte-Identical
> *Check that correction requests with an image remain byte-identical to before.*

1. **Invocation Contract (`src/requirement_planner.py:195, 299`):**
   - `source_image: PlannerImage | None` has **no default value**.
   - Correction callers always pass their `PlannerImage`. If a correction caller omits `source_image`, Pydantic validation fails immediately with `ValidationError` (`test_source_image_field_is_required_but_nullable`).
2. **Correction Gate Invariant (`src/correction_gate.py:31-35`):**
   ```python
   image = planning.source_image
   if image is None:
       raise ValueError("planning image is missing for correction request")
   ```
   - Guarantees correction requests cannot proceed without an image canvas.
3. **Provider Attachment Equality:**
   - For Qwen, when `prompt.include_source_image` is `True` and `invocation.source_image` is present: `require_prompt_source_image` returns the image. `InlineImageAttachment` fields (`label`, `image_id`, `sha256`, `media_type`, `width`, `height`, `data`) and `images=(attachment,)` match pre-change lines 84-110 byte-for-byte.
   - For Gemini, `types.Part.from_bytes(data=source.data, mime_type=source.media_type)` matches pre-change lines 193-197 byte-for-byte.
   - For Claude, `ClaudeImage("SOURCE", media_type=source.media_type, data=source.data)` matches pre-change line 22 byte-for-byte.
   - For VLM Diagnostic, inline attachment construction matches pre-change line 1543.
4. **Digest Binding:**
   - In `render_requirement_planner_prompt_for_envelopes`, when `source_image` is provided, `payload["source_image"]` dictionary, prompt system text additions, and SHA-256 prompt digest calculation are unchanged from base `7686879`.

---

### Check 3: Generation Planning Contracts
> *Check that `generation_planning` makes exactly one planner call per job from the original prompt only and `is_trusted_generation_ledger` binds to the exact prompt and requires COMPLETE plus TRUSTED.*

1. **Single Call & Original-Prompt Exclusivity (`src/generation_planning.py:70-83`):**
   - Constructs `original` via `build_verified_prompt_envelope` with `role=PromptRole.ORIGINAL` and `raw_content=original_prompt`.
   - Constructs invocation with `original_prompt=original`, `enhanced_prompt=None`, `source_image=None`.
   - Executes `ledger = (await service.plan(invocation)).ledger` exactly once.
   - Spy test `test_plan_generation_prompt_makes_one_service_call` verifies `len(seen) == 1`, `attempt == NORMAL`, and confirms downstream consumers receive the identical frozen `RequirementLedger` instance (`len({id(item) for item in consumers}) == 1`).
2. **Authoritative Prompt Binding (`src/generation_planning.py:86-92`):**
   ```python
   if (
       ledger.original_prompt_id != original.prompt_id
       or ledger.original_prompt_sha256 != original.sha256
       or ledger.enhanced_prompt_id is not None
   ):
       raise GenerationPlanningError("planner ledger is not bound to the original prompt")
   ```
   - Rejects any mismatch in prompt ID, prompt SHA-256 digest, or presence of an enhanced prompt ID with `GenerationPlanningError`. Tested against substitutions in `test_plan_generation_prompt_rejects_unbound_ledger`.
3. **Trust Predicate (`src/generation_planning.py:25-38`):**
   ```python
   def is_trusted_generation_ledger(ledger: RequirementLedger) -> bool:
       return (
           ledger.status is LedgerStatus.COMPLETE
           and ledger.coverage_verdict is CoverageVerdict.TRUSTED
       )
   ```
   - Strictly enforces **both** `LedgerStatus.COMPLETE` and `CoverageVerdict.TRUSTED`.
   - A reply that leaves words uncovered retains `status == COMPLETE` but yields `coverage_verdict == NEEDS_REVIEW`, correctly failing `is_trusted_generation_ledger` (`test_inexact_excerpts_never_become_trusted`).

---

### Check 4: Pre-Mortem Attack Catalogue Audit
> *Check that every pre-mortem item has a tracked test or a justified rejection.*

All 14 attack scenarios for `GEN-PLANNER` in `notes/premortem.md:32-222` are addressed in `notes/task-file.md:85-101` and tested in `tests/unit/test_generation_planner.py`:

| Pre-Mortem ID | Attack Description | Disposition | Tracked Test in `test_generation_planner.py` | Assertion Type |
|---|---|---|---|---|
| **ATK-PLAN-UNI-01** | Multibyte Diacritic Normalization (NFC vs NFD) | Accepted | `test_exact_slice_replies_complete_for_nfc_and_nfd` (line 656) | Parametrized NFC/NFD; asserts exact slice match & `is_trusted_generation_ledger` |
| **ATK-PLAN-UNI-02** | LLM Auto-Correction of Misspellings / Proper Nouns | Accepted | `test_inexact_excerpts_never_become_trusted` (line 669), `test_exact_slices_always_complete_property` (line 714), `test_inexact_excerpt_never_completes_property` (line 727) | Asserts inexact excerpts dropped; `coverage_verdict == NEEDS_REVIEW`; 2 Hypothesis properties |
| **ATK-PLAN-NEG-01** | Negated Entity Promoted to Generative Requirement | Accepted | `test_text_only_ledger_keeps_negative_and_count_kinds` (line 436) | Asserts `"no hat"` extracted as `negative` kind |
| **ATK-PLAN-NEG-02** | Quantity Conflated with Loose Attribute | Accepted | `test_text_only_ledger_keeps_negative_and_count_kinds` (line 436) | Asserts `"exactly two tails"` extracted as `count` kind |
| **ATK-PLAN-ID-01** | Multi-Pass Ledger Generation (R-206 violation) | Accepted | `test_plan_generation_prompt_makes_one_service_call` (line 315) | Spy test asserts exactly 1 plan call, frozen ledger reused across consumers |
| **ATK-PLAN-ID-02** | Enhanced Prompt Contaminating Requirements | Accepted | `test_text_only_invocation_keeps_prompt_role_rules` (line 207), `test_plan_generation_prompt_rejects_unbound_ledger` (line 359) | Asserts `ValueError` and `GenerationPlanningError` when enhanced prompt is present/authoritative |
| **ATK-PLAN-ID-03** | Prompt Digest Collision (Text-Only vs Image) | Accepted | `test_rendered_prompt_binds_source_image_presence` (line 223), `test_text_only_render_property` (line 241) | Asserts `prompt.sha256` differs between `include_source_image=False` and `True` |
| **ATK-PLAN-CON-01** | Semaphore / Queue Slot Leak on Exception | Accepted | `test_provider_exception_releases_slot_and_queue` (line 447) | Mock provider raises `RuntimeError`; asserts `active == 0`, subsequent plan succeeds |
| **ATK-PLAN-CON-02** | GPU VLM Client Context Leak on 8 GB Profile | Accepted | `test_qwen_text_only_request_has_no_image_and_context_closes` (line 472) | Asserts client context manager records `["enter", "exit"]` before return |
| **ATK-PLAN-PROT-01** | Unconditional Image Dereferencing in Adapters | Accepted | `test_qwen_text_only_request_has_no_image_and_context_closes` (line 472), `test_gemini_text_only_request_has_single_text_part` (line 537), `test_claude_text_only_request_has_single_text_block` (line 552), `test_diagnostic_planner_stage_accepts_text_only_invocation` (line 623) | Asserts all four adapters succeed with `source_image=None` without raising `AttributeError` |
| **ATK-PLAN-PROT-02** | Service Invariant Violation (`include=True`, `image=None`) | Accepted | `test_service_refuses_include_source_image_without_image` (line 271), `test_facade_refuses_a_service_that_shows_source` (line 303), `test_providers_refuse_include_without_image` (line 566) | Asserts `PlannerSourceImageMissingError` raised with zero admissions |
| **ATK-PLAN-PROT-03** | Windows CRLF vs LF Normalization | **Justified Rejection** | `test_crlf_prompt_bytes_are_bound_unchanged` (line 409) | Rejection justified: prompt envelopes must preserve raw bytes verbatim for digest integrity. Asserts CRLF raw text preserved and bound unchanged |
| **ATK-PLAN-FAIL-01** | Unauthorized Cloud Fallback Dispatch | Accepted | `test_gemini_fallback_requires_allow_cloud` (line 545) | Asserts when `allow_cloud=False`, Gemini fallback is skipped and `calls == []` |
| **ATK-PLAN-FAIL-02** | Status-Only Ledger Trust Fallback | **Justified Refinement** | `test_review_ledger_is_returned_unchanged` (line 421), `test_inexact_excerpts_never_become_trusted` (line 669) | Refinement justified: `status == COMPLETE` alone is insufficient; trust requires `status is COMPLETE and coverage_verdict is TRUSTED` |

---

### Check 5: Real Assertions, Configuration Audit, and Literal Classes
> *Check that tests are real assertions, configuration audit is complete, and literal classes are verified.*

1. **Test Assertions Integrity:**
   - All 35 tests in `tests/unit/test_generation_planner.py` contain concrete assertions (verifying specific return types, exception codes, digest inequality, JSON structure, call counts, and event lifecycle sequences).
   - Includes 3 Hypothesis property-based tests (`test_text_only_render_property`, `test_exact_slices_always_complete_property`, `test_inexact_excerpt_never_completes_property`).
   - Double/mock verification: Labelled doubles (`EchoProvider`, `ScriptedProvider`, `FakeModels`, `ClaudeFakeClient`) are explicitly marked as CPU doubles without fabricated live claims.
2. **Configuration Audit Verification:**
   - `planner.include_source_image` (`config.py:3733`, `StrictBool`): Class `configurable`. Semantics unchanged for correction; gains request-time fail-closed refusal when `source_image is None`.
   - `allow_cloud`: Class `configurable` (per-invocation boolean without hidden default).
   - Error code `PLANNER_SOURCE_IMAGE_MISSING_CODE`: Class `protocol-bound`.
   - Facade contracts (`PromptRole.ORIGINAL`, `enhanced_prompt=None`, `TypeError` validations): Class `safety-bound`.
   - No hardcoded machine paths, unclassified literals, or hidden deployment defaults were introduced in the diff.

---

## 4. Coverage Table

| Dimension | Scope / Component | Status | Evidence / Verification Method |
|---|---|---|---|
| Text-Only Planning (Qwen) | `qwen_requirement_provider.py` | CLEAN | Verified via `test_qwen_text_only_request_has_no_image_and_context_closes` (0 image attachments, clean context exit) |
| Text-Only Planning (Gemini) | `gemini_flash_lite_planner.py` | CLEAN | Verified via `test_gemini_text_only_request_has_single_text_part` (1 text part only) |
| Text-Only Planning (Claude) | `claude_requirement_provider.py` | CLEAN | Verified via `test_claude_text_only_request_has_single_text_block` (1 text block only) |
| Text-Only Diagnostic Stage | `vlm_diagnostic.py` | CLEAN | Verified via `test_diagnostic_planner_stage_accepts_text_only_invocation` (`images == ()`) |
| Correction Gate Isolation | `correction_gate.py` | CLEAN | Verified via `test_correction_gate_refuses_text_only_planning_invocation` (`ValueError` raised) |
| Invariant Refusal (Service) | `requirement_planner.py` | CLEAN | Verified via `test_service_refuses_include_source_image_without_image` (4 parameter combinations x 2 formats) |
| Invariant Refusal (Render) | `requirement_planner.py` | CLEAN | Verified via `test_text_only_render_property` (Hypothesis property) |
| Invariant Refusal (Providers) | Qwen, Gemini, Claude providers | CLEAN | Verified via `test_providers_refuse_include_without_image` (all 3 providers raise without network entry) |
| Facade Contract & Dispatch | `generation_planning.py` | CLEAN | Verified via `test_plan_generation_prompt_makes_one_service_call`, `test_plan_generation_prompt_argument_contracts` |
| Prompt & Digest Binding | `generation_planning.py` | CLEAN | Verified via `test_plan_generation_prompt_rejects_unbound_ledger` (substitutions of id, text, enhanced identity) |
| Trust Predicate Logic | `generation_planning.py` | CLEAN | Verified via `test_inexact_excerpts_never_become_trusted` (COMPLETE with NEEDS_REVIEW yields untrusted) |
| Unicode Diacritic Handling | `requirement_planner.py` | CLEAN | Verified via `test_exact_slice_replies_complete_for_nfc_and_nfd`, 2 Hypothesis properties |
| Windows CRLF Preservation | `generation_planning.py` | CLEAN | Verified via `test_crlf_prompt_bytes_are_bound_unchanged` |
| Concurrency & Resource Safety | `requirement_planner.py` | CLEAN | Verified via `test_provider_exception_releases_slot_and_queue` |
| Mutation Testing | Changed lines in src diff | CLEAN | 10 mutants designed and killed (M01-M10) |
| Static Lint & Types | Changed and new modules | CLEAN | Ruff format clean, Ruff check clean, Mypy win32 & Linux platform clean |

---

## 5. not_run

1. **Live Network & Cloud Provider Inference:**
   - Live calls to external hosted Gemini, Claude, or Qwen APIs were not executed. Labelled deterministic CPU test doubles were inspected in accordance with project test rules.
2. **Physical Accelerator Inference:**
   - Physical GPU VRAM memory management and CUDA kernel execution were not run. Execution logic was verified on CPU test harnesses.
3. **Shell Commands & Local Test Execution:**
   - Per review instructions ("run no commands unless the task says so"), automated test suites were verified by code and transcript analysis rather than re-running test commands during this review turn.
4. **Out-of-Scope Files:**
   - Only the specified files (`notes/brief.md`, `notes/task-file.md`, `notes/premortem.md`, `src/planner-src.diff`, `src/planner-tests.diff`, `src/generation_planning.py`, `src/requirement_planner.py`) were opened and inspected. Unlisted files and paths outside the workspace boundary were not accessed.

## PM triage
- PASS accepted; F-01..F-03 P3 notes (no fix). Opus QA pending.
