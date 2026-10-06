# R3-T: Support deadline leak and report accounting allowlist

## Task brief

- **Task name:** R3-T, support-deadline handoff fix and the WP8 report accounting allowlist.
- **Responsible role:** Developer.
- **Task difficulty and assigned model:** moderately hard and high-risk, because it touches the deadline and lifecycle path and the Images Edit served-evidence hash scope.
  - Tier 2, attempt 1: Codex `gpt-6.1-sol`.
  - Review: a fresh Sol 6.1 and Opus 5.5 (`opus-qa-high`).
- **Reasoning effort and reason:** high. The change is small, but every route consumer and every deadline variable must be traced exactly. Earlier fixes landed on the wrong budget twice.
- **Preloaded skills:** none (Codex host); the config-audit and handoff sections below are mandatory.
- **Branch and worktree:** `r3-deadline-20261006` at `.tmp/worktrees/r3-deadline`, based on main `fbaee3b`. It merges in the R3 batch, after the R2 push.
- **PM decision record:** made under decision 151 while the user is away, pending user review.

### Objective

1. **Defect D1, deadline leak (production code).** The candidate pipeline must run on the candidate deadline, not the support-assembly deadline.
   - `CandidateExecutionContext.support_deadline_monotonic` must bound only support assembly.
   - Edit, technical verification, composite, visual verification and the result gate must be bounded by `context.deadline_monotonic`.
2. **Defect D2, report accounting.** `src/image_correction/wp8_report.py` `_TERMINAL_STOPS[Outcome.REVIEW]` lacks `candidate_outcome_not_retry_safe`. Rows that stop there stay "unprocessed", so `run_accounting` can never be true for them.
   - Add it, after confirming from `candidate_coordinator.py` that this reason is only ever produced for the `needs_review` outcome.
   - Check the other coordinator and job stop reasons the same way (sibling sweep). Report any other missing reason the coordinator can emit. Do not add a reason you cannot trace to a producer.

### Root cause (PM RCA, read-only; full text in main `.tmp/wp8-operator/qwen-timeout-rca.md`)

1. **`src/image_correction/candidate_coordinator.py:419-437`:**
   - `work_deadline = t0 + min(candidate_timeout, remaining job) - cleanup`;
   - `support_deadline = min(work_deadline, t0 + support_timeout_seconds)`.
2. **`src/image_correction/openai_images_correction_route.py:530-537`** builds `SupportAssemblyRequest(deadline_monotonic=context.support_deadline_monotonic)`.
3. **`src/image_correction/support_assembly.py:1293`** (`_pipeline_input`) copies that value into `CorrectionPipelineInput.deadline_monotonic`.
4. **`src/image_correction/correction_pipeline.py`** times out at `result_gate` (`:1022-1034`, `:1358`, `:1387-1400`) once `now >= work.deadline_monotonic`. That is 300 s after `t0` in the WP8 Qwen profile, although the candidate budget was 1620 s.
5. **Live evidence:** wp8-final-q Qwen C01 and C10 finished every stage at 306.7 s and 310.6 s and ended `timed_out ["deadline_exceeded"]`. C07 passed with 0.6 s to spare. wp8-final-e C01 had the same cause.
6. **The same leak exists in the Gemini route**, `src/image_correction/gemini_correction_route.py:378-416`. `correction_api.py:403-409` uses `binding.work.deadline_monotonic` as an upper cap. Trace whether the HTTP reviewed-execution path inherits the support deadline, and fix it if it does.

Suggested minimal fix (verify; do not copy blindly). After `composer.compose(...)` in both routes, run the pipeline on:

```python
work = binding.work.model_copy(update={"deadline_monotonic": context.deadline_monotonic})
```

- In the Gemini route, keep the existing `edit_request` rewrite on top of that.
- If `CorrectionPipelineInput` validates `deadline_monotonic` against another field, or `support_assembly` reads the same value later, handle that explicitly.
- **Invariant to state and test:** the pipeline deadline equals `context.deadline_monotonic`. Support assembly is bounded by `context.support_deadline_monotonic`. No stage of the pipeline reads the support deadline.

### Pre-mortem attack catalogue (PM, cross-family; turn it into a tracked test table in attempt 1)

| Class | Attack | Expected |
|---|---|---|
| Deadline binding | Pipeline ends after the support deadline but before the candidate deadline (Images Edit) | Not `timed_out`; normal status |
| Deadline binding | The same for the Gemini route | Not `timed_out` |
| Deadline binding | Pipeline ends after the candidate deadline | `timed_out` / `deadline_exceeded` at the stage where it is detected |
| Deadline binding | Support assembly (SAM) still running at the support deadline | Support refusal / timeout as today, unchanged |
| Deadline binding | Support deadline equals work deadline (support_timeout >= candidate budget) | Unchanged behaviour |
| Sibling path | HTTP reviewed-execution path in `correction_api.py` | Uses the candidate deadline, never larger than the request or job deadline |
| Lifecycle | Cancellation during edit after the support deadline | Still cancels promptly; nothing extends cancellation or cleanup time |
| Lifecycle | Watchdog / cleanup reserve | The pipeline deadline never exceeds `work_deadline` (which already subtracts cleanup) |
| Evidence | The served-evidence hash scope test | Fails or updates honestly; record which scope hashes change. Do not edit evidence files or rebind the hashes. |
| Accounting | A row stopping with `candidate_outcome_not_retry_safe` | Counted as processed `review`; `run_accounting` can become true |
| Accounting | An unknown stop reason | Still unprocessed (fail-closed allowlist kept) |

### Scope and affected files

- `src/image_correction/openai_images_correction_route.py`
- `src/image_correction/gemini_correction_route.py`
- `src/image_correction/correction_api.py`, only if the trace shows it inherits the leak
- `src/image_correction/wp8_report.py`
- tests in `tests/unit/test_openai_images_correction_route.py`, `tests/unit/test_gemini_correction_route.py` and `tests/unit/test_wp8_report.py`, or the correct existing files
- this task file

Do NOT change `candidate_coordinator.py` deadline arithmetic, `wp8_evaluation.py` floors, configs or evidence files unless the trace proves it is needed. If it is needed, stop and explain why in the handoff.

### Expected output

- Code and tests on the branch. Codex cannot commit; the PM commits.
- The completion report, configuration audit and handoff appended to this file.

### Acceptance criteria

1. Regression tests per route, using labelled test doubles and a fake clock:
   - the pipeline outlives the support deadline but stays inside the candidate deadline, and ends non-timed-out;
   - the pipeline outlives the candidate deadline and ends `timed_out`.
   - Each test must fail on the base commit; prove it with a quick revert or mutant.
2. Support assembly is still bounded by the support deadline, and a test proves it.
3. The `wp8_report` allowlist test shows `candidate_outcome_not_retry_safe` maps to processed `review`, and that an unknown reason stays unprocessed.
4. Sibling sweep recorded: every reader of `support_deadline_monotonic` and of `CorrectionPipelineInput.deadline_monotonic`, with a verdict for each.
5. Ruff, flake8 and mypy are clean on the changed files. The delta tests pass with `-n 2` at most.
6. 3-10 targeted mutants on the changed lines, recorded.
7. List the evidence hash scopes affected, with expected requalification: the Images Edit served-evidence scope (`images_edit_served_evidence.py:190-289`) and anything else that hashes these files. Do not requalify here; it is R3 merge work.

### Constraints and security cautions

- **Python:** use `.venv\Scripts\python.exe -s` with PYTHONDONTWRITEBYTECODE=1 and PYTHONNOUSERSITE=1. Assert the `image_correction` import origin is this worktree's `src`.
- **Writes:** TMP, TEMP and pytest basetemp under `.tmp/worktrees/r3-deadline/.tmp/`.
- **Forbidden:** GPU, network, installs, the full suite, `.secrets/`, git writes.
- **Cleanup:** delete scratch trees before handoff.
- **Main checkout is off-limits.** Do not touch it or `runs/`; WP8 evidence is sealed there.

### What must not be repeated

- Do not raise `candidate_timeout_seconds` or change profile floors as the fix. It cannot affect this deadline (`61eecac`).
- Do not set `support_timeout_seconds` above 600; it is refused.

### Configuration impact

- **Affected settings:**
  - `correction.service.support_timeout_seconds` (schema `src/image_correction/config.py`, about `:5065`; profiles under `configs/`): its runtime meaning narrows to the support-assembly bound only, which is what its name and the floor model already assume.
  - `correction.service.candidate_timeout_seconds`: it now bounds the whole pipeline, as documented.
- **No new setting and no default change.** The fix makes existing configured values take the effect their schema documents.
- **Docs:** add a doc update where the README, `docs/` or `config.py` comments describe these deadlines; list them in the handoff. The PM updates docs at acceptance.
- **Profiles:** no profile value changes.

## Completion report

(implementer appends)

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**
