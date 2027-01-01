> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-PLANNER a1: text-only planner for generation

## Task brief

- **Task name:** R3-GEN-PLANNER attempt 1 (GEN-PLANNER, task 2 of `tasks/GEN_PIPELINE_TASK_SPLIT.md` on main).
- **Responsible role:** Developer.
- **Task difficulty and assigned model:** high-risk (planner is inside correction evidence hash scopes). Claude Code, Sonnet 5.5, `sonnet-implementer-high`. Reviewers: `opus-qa-high` + Gemini.
- **Reasoning effort and reason:** high; the invariant must hold across three providers and the correction path stays byte-identical.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Objective:** `RequirementPlanningInvocation.source_image` becomes `PlannerImage | None`; `include_source_image=true` without an image is refused (`planner_source_image_missing`); every consumer is fixed; new `generation_planning.plan_generation_prompt` (one planner call per job, original prompt only, ledger reused). Requirements: R-002, R-003, R-206, R-219..R-233; decisions 223-227. Design: N078 section 3.1.
- **Current status:** IMPLEMENTING (attempt 1).
- **What was already done:** design N078 and the pre-mortem catalogue read; base `7686879` verified.
- **Scope and affected files:** see "Files changed" in the Completion report.
- **Expected output:** code, tracked tests (pre-mortem table), this task file, one-page handoff.
- **Acceptance criteria:** planner runs with `source_image=None` on each provider (labelled doubles); `include_source_image=true` without image refused; correction behaviour byte-identical (existing planner/correction tests unchanged and passing); one planner call per job (spy); pre-mortem table tracked; Hypothesis property for the binding rule.
- **Constraints and security cautions:** no commits; no `.secrets`; no network, GPU or provider calls; docs once at acceptance (none edited in this attempt).
- **What must not be repeated:** n/a (first attempt).

User words (acceptance is checked against these):

- "Tui tưởng đường generate là làm 2 điều lấy prompt user truy vấn vi6 database lấy top k keyword trong từng keyword lấy top m ảnh reference sau đó làm ảnh reference cùng với prompt để làm input (có thể qua một cái VLM enhance hoặc ko) sau đó đưa prompt/enhance prompt ... + ảnh reference nếu có (ko thì vẫn generate) để generate luôn"
- "Tui nghĩ service sinh ảnh và service edit tui nghĩ chung ý nhỉ tại nó chỉ khác thêm ảnh input thui"

### Research required before code

1. Does each provider SDK accept a text-only planner request (no image part) in the installed versions?
2. Which lines of the design's consumer list are still true at base `7686879`?
3. Which evidence hash scopes contain the files this task edits?

### Configuration impact

- **New settings:** none.
- **Existing `planner.include_source_image`** (`config.py:3733`, `StrictBool`, required in every profile): semantics unchanged for correction (always supplies an image). It gains a request-time refusal: `true` with an invocation that has no image raises `PlannerSourceImageMissingError` (`planner_source_image_missing`) before admission. Generation profiles must keep `include_source_image: false`; a `true` planner cannot serve generation and fails closed (never silently text-only).
- **Profiles:** no profile or schema edit (all tracked profiles already declare `include_source_image: false`; verified by grep in the Completion report).
- **Evidence:** planner modules are in correction hash scopes; the requalification list is in the Completion report.

## Completion report

### Work completed (files changed, worktree `.tmp/worktrees/r3-gen-planner`, base `7686879`, nothing committed)

| File | Change |
|---|---|
| `src/image_correction/requirement_planner.py` | `RequirementPlanningInvocation.source_image: PlannerImage \| None` (required, nullable, no default); `PLANNER_SOURCE_IMAGE_MISSING_CODE` and `PlannerSourceImageMissingError` (copy/pickle safe); `require_prompt_source_image` (single provider-side guard); `RequirementPlannerService.include_source_image`; `plan()` refuses before admission; `render_requirement_planner_prompt` refuses include=true without image |
| `src/image_correction/qwen_requirement_provider.py` | attaches the image only through the guard (0 or 1 attachment) |
| `src/image_correction/gemini_flash_lite_planner.py` | `_validate_request` returns `PlannerImage \| None`; text-only request has one text `Part` |
| `src/image_correction/claude_requirement_provider.py` | image block only through the guard |
| `src/image_correction/vlm_diagnostic.py` | `planner_stage` attaches the image only through the guard |
| `src/image_correction/correction_gate.py` | `_validate_planning_identity` raises `ValueError` when the planning image is missing (consumer not in the design list; needed for typing and keeps correction image-grounded) |
| `src/image_correction/generation_planning.py` (new) | `plan_generation_prompt(service, *, request_id, original_prompt, allow_cloud) -> RequirementLedger`; `is_trusted_generation_ledger`; `GenerationPlanningError` |
| `tests/unit/test_generation_planner.py` (new) | 35 tests incl. 3 Hypothesis properties, pre-mortem map in the module docstring |

Design consumer list vs base: `sprint4_evaluation.py:846` is an `AuditInvocation` (no change); `correction_production.py:893` is a constructor call that still passes an image (no change); `correction_gate.py:674` was the unlisted consumer (fixed).

### Fail-closed invariant

A planner invocation without a source image is admitted only when the service does not show SOURCE. include_source_image=true without an image is refused (`planner_source_image_missing`) before admission, rendering or any provider call; providers dereference an image only when the rendered prompt includes it. The generation ledger is returned only when bound to the exact original prompt (id, sha256, no enhanced prompt). Trust is `status COMPLETE and coverage_verdict TRUSTED` (`is_trusted_generation_ledger`); status alone is not trust.

### Research evidence

| Source and version | Raw or summary | Finding | Class |
|---|---|---|---|
| openai 3.13.0 (`.venv`, chat message content) | summary of installed source | `content` accepts a text-only string or parts; the Qwen client builds messages inline and sends images only when attachments exist | code inspection |
| google-genai 2.23.0 `types.Content.parts` | summary of installed source | `parts` is a list of `Part`; a single text `Part` is valid | code inspection |
| anthropic 1.12.1 messages content blocks | summary of installed source | content blocks list may hold only a text block | code inspection |
| `claude_client.py`, `qwen_client.py`, `gemini_flash_lite_planner.py` at base | raw | image parts are added only from the attachment/source fields | code inspection |
| Base `7686879` consumer list | raw grep | see "Design consumer list vs base" above | code inspection |
| All tracked `configs/*.yaml` | raw grep | every profile declares `planner.include_source_image: false` (18 files) | code inspection |
| Labelled provider doubles in `test_generation_planner.py` | CPU test | each provider builds a valid text-only request and the guard refuses include=true without image | mock_contract (no live provider call) |

Live acceptance of a text-only request by the real providers is `not_run`.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Show SOURCE to the planner | `planner.include_source_image` (`config.py:3733`, `StrictBool`, existing) | now also refused at request time when no image | all 18 tracked profiles declare `false`; none edited | `test_service_refuses_include_source_image_without_image` (include true/false x image yes/no), `test_providers_refuse_include_without_image`, `test_facade_refuses_a_service_that_shows_source`, `test_text_only_render_property` | configurable (existing) |
| Cloud fallback consent | caller argument `allow_cloud` into `RequirementPlanningInvocation.allow_cloud` (no default in the facade) | `bool` type check | n/a (per-call) | `test_gemini_fallback_requires_allow_cloud`, `test_plan_generation_prompt_makes_one_service_call` (M07 kills a forced True) | configurable |
| Error code `planner_source_image_missing` | n/a | named constant | n/a | `test_service_refuses_include_source_image_without_image` | protocol-bound |
| Error message strings | n/a | n/a | n/a | message matched in tests | protocol-bound |
| Prompt role `ORIGINAL`, `enhanced_prompt=None` in the facade | n/a (generation planning uses the original prompt only, R-206) | identity check in facade | n/a | `test_plan_generation_prompt_rejects_unbound_ledger` | safety-bound |
| `TypeError` argument contracts in the facade | n/a | type checks | n/a | `test_plan_generation_prompt_argument_contracts` | safety-bound |

No new numeric, path, model, device, worker, retry, deadline or cache literal was added (literal scan of `git diff -U0 -- src/` plus the new module: only error messages, the error-code constant and docstrings). No `defect` rows.

### Pre-mortem dispositions (`gen-w1-premortem-gemini-20261009.md`, GEN-PLANNER)

| Attack | Disposition | Tracked test |
|---|---|---|
| UNI-01 NFC/NFD excerpt | accepted; exact slice completes for both | `test_exact_slice_replies_complete_for_nfc_and_nfd` |
| UNI-02 inexact excerpt | accepted; never trusted | `test_inexact_excerpts_never_become_trusted`, 2 properties |
| NEG-01/02 negation and count kinds | accepted | `test_text_only_ledger_keeps_negative_and_count_kinds` |
| ID-01 one call, ledger reuse | one call proven; reuse by later stages deferred to GEN-PIPELINE (review F2) | `test_plan_generation_prompt_makes_one_service_call` (spy) |
| ID-02 role rules | accepted | `test_text_only_invocation_keeps_prompt_role_rules` |
| ID-03 image presence bound in prompt hash | prompt half accepted; the ledger is byte-identical with and without the image, so whether a generation ledger may enter correction is deferred to GEN-PIPELINE (review F3) | `test_rendered_prompt_binds_source_image_presence` |
| CON-01/02 slot and queue release | accepted | `test_provider_exception_releases_slot_and_queue`, `test_qwen_text_only_request_has_no_image_and_context_closes` |
| PROT-01 providers text-only | accepted | qwen, gemini, claude and diagnostic text-only tests |
| PROT-02 include without image | accepted (refusal) | `test_service_refuses_include_source_image_without_image` |
| PROT-03 CRLF normalization | rejected as specified: the envelope keeps raw bytes unchanged (normalizing would break byte-binding) | `test_crlf_prompt_bytes_are_bound_unchanged` |
| FAIL-01 cloud fallback | accepted | `test_gemini_fallback_requires_allow_cloud` |
| FAIL-02 status-only trust | corrected: invariant is COMPLETE and TRUSTED coverage; a COMPLETE ledger can carry coverage NEEDS_REVIEW | `test_review_ledger_is_returned_unchanged`, `test_inexact_excerpts_never_become_trusted` |

### Commands and results

| Check | Command (project `.venv`, `PYTHONNOUSERSITE=1`, project-local TEMP, `ANTHROPIC_*` removed, via `.tmp/pm-scripts/test_slot.py`) | Result | Class |
|---|---|---|---|
| Delta suite (56 test files, `-n 2`, before the final pickle tweak) | `run_delta.ps1 -Label d1` | 7016 passed, 3 skipped, 3 failed in 1190 s | unit |
| The 3 failures | replayed on a `git archive 7686879` allowlist export | the same 3 fail on pristine base, so pre-existing and unrelated: `test_vlm_diagnostic_config.py::test_enabled_block_requires_the_vision_profile` (preservation_mode required), `test_wp12_service_boundary.py::test_editor_serve_wires_the_inbound_key_as_its_authorization_value` (allow_tf32 attr), `test_flux2_private_http.py::test_windows_venv_launcher_and_real_child_share_the_owned_job` (worktree has no `.venv`) | unit |
| After final edit | new file + `test_requirement_planner`, `test_gemini_flash_lite_planner`, `test_qwen_requirement_provider`, `test_evidence_hash_scopes` | 275 passed | unit |
| Format | `ruff format --check src tests scripts` | `632 files already formatted` | static |
| Lint | `ruff check src tests scripts` | `All checks passed!` | static |
| Types | `mypy src` and `mypy --platform linux src` | `Success: no issues found in 229 source files` (both) | static |
| Line endings | CR byte count on all changed and new files | 0 | static |
| Existing planner/correction tests | unchanged files | pass (correction behaviour byte-identical) | unit |

### Mutants (copied allowlist tree, focused tests, baseline 36 passed)

| ID | Changed line | Result (first failing test) |
|---|---|---|
| M01 | service pre-check removed | KILLED (`test_service_refuses_include_source_image_without_image`) |
| M02 | render check removed | KILLED (`test_text_only_render_property`) |
| M03 | guard ignores include flag | KILLED (`test_qwen_text_only_request_has_no_image_and_context_closes`) |
| M04 | guard allows include without image | KILLED (`test_providers_refuse_include_without_image`) |
| M05 | ledger digest binding dropped | KILLED (`test_plan_generation_prompt_rejects_unbound_ledger`) |
| M06 | trust predicate drops coverage | KILLED (`test_inexact_excerpts_never_become_trusted`) |
| M07 | cloud consent forced on | KILLED (`test_plan_generation_prompt_makes_one_service_call`) |
| M08 | Gemini dereferences missing image | KILLED (`test_gemini_text_only_request_has_single_text_part`) |
| M09 | Claude dereferences missing image | KILLED (`test_claude_text_only_request_has_single_text_block`) |
| M10 | correction gate accepts text-only | KILLED (`test_correction_gate_refuses_text_only_planning_invocation`) |

The optional-message tweak of `PlannerSourceImageMissingError` is covered by `test_missing_image_error_survives_copy_and_pickle` (no separate mutant).

### Evidence hash scopes changed (requalification list)

Modules changed inside scopes: `requirement_planner`, `qwen_requirement_provider`, `gemini_flash_lite_planner`, `claude_requirement_provider`, `correction_gate`. `vlm_diagnostic` and the new `generation_planning` are in no `*IMPLEMENTATION_FILES` scope, but `reviewed_placement.placement_implementation_sha256()` hashes the whole package, and `image_generation.implementation_digest()` covers the five changed in-scope modules (review F1; both fail closed, no tracked profile sets a generation `evidence_path`). Scope constants whose hash changes (import closures of the entry roots; `test_evidence_hash_scopes.py` passes):

- `images_edit_qualification.IMPLEMENTATION_FILES` and `MICRO_BATCH_IMPLEMENTATION_FILES`
- `images_edit_served_evidence.CAPACITY_ONE_IMPLEMENTATION_FILES` and `MICRO_BATCH_IMPLEMENTATION_FILES`
- `images_edit_capacity_one_qualification.CAPACITY_ONE_IMPLEMENTATION_FILES` and `IMPLEMENTATION_FILES`
- `gemini_reference_smoke.IMPLEMENTATION_FILES`
- `flux2_private_http.IMPLEMENTATION_FILES`
- `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`

Unchanged: `editor_concurrency_smoke`, `embedding_live_smoke`, `flux2_service_concurrency_smoke`, `qwen21_qualification.BASE_/SERVICE_IMPLEMENTATION_FILES`. Whether stored hashes bound to the changed scopes must be re-qualified is the PM's call; hash-binding tests were not edited.

### Problems, risks and remaining work

- A deployment whose planner profile has `include_source_image: true` cannot serve generation (it fails closed). GEN-CONFIG/GEN-PIPELINE must validate this or use a separate generation planner service.
- GEN-PIPELINE must cap on `is_trusted_generation_ledger` (COMPLETE and TRUSTED), not on status alone (`ledger_untrusted`).
- Excerpt binding stays first-occurrence (existing rule), so an excerpt like "a" beside "aa" is ambiguous and not trusted.
- Live text-only acceptance by Qwen, Gemini and Claude is `not_run`.

### Lessons learned

- The host session exports `ANTHROPIC_*`, which the Claude tests refuse by design; strip them in the test runner (cost 39 false failures).
- A runner script that builds paths with `Path + str` fails only at run time; smoke the runner before the long run.

## Handoff

- **Current status:** REVIEWING (attempt 1 complete, awaiting `opus-qa-high` and Gemini review).
- **What was already done:** code, 35 tests, 10 killed mutants, ruff, mypy (win32 and linux), delta suite (3 pre-existing base failures proven on a base export), hash-scope list.
- **What the next agent must do:** review the six edited modules and the new facade; GEN-CONFIG/GEN-PIPELINE adopt `plan_generation_prompt` and `is_trusted_generation_ledger`; PM decides the requalification of the listed hash scopes; docs and LESSONS_LEARNED once at acceptance.
- **What must not be repeated:** do not replay the 3 base failures as regressions; do not rerun the delta suite (only the final-edit set changed); do not relax the include=true refusal into a silent text-only fallback.
