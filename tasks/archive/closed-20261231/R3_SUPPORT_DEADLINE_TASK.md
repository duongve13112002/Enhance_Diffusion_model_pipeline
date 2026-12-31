> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

Completion appended under Attempt 1 completion report below.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|

## Handoff

- **Current status:** See the completed four-label handoff below.
- **What was already done:** PM brief, RCA and attack catalogue were available before implementation; completion is below.
- **What the next agent must do:** See the completed four-label handoff below.
- **What must not be repeated:** Timeout widening, wrong budget/profile fixes, sealed-evidence edits or hash rebinding.

## Implementer pre-edit template and plan

# Agent Task and Configuration Audit Template

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:** R3-T / tier 2 attempt 1
- **Responsible role:** Implementer.
- **Task difficulty and assigned model:** Codex host, assigned gpt-6.1-sol / tier 2 attempt 1; high-risk deadline and evidence path.
- **Reasoning effort and reason:** Assigned high; trace all budget consumers and failure paths.
- **Preloaded skills:** None, as assigned.
- **Objective:** Restore both candidate deadlines and the traced REVIEW accounting entry.
- **Current status:** PLANNING.
- **What was already done:** PM brief, RCA and attack catalogue were available before implementation; completion is below.
- **Scope and affected files:** Both candidate routes, WP8 report, scoped tests and this task file; API runtime only if the trace requires it.
- **Expected output:** Uncommitted patch, tests, configuration audit and four-label handoff.
- **Acceptance criteria:** The numbered task-brief gates above, with results and remaining limitations recorded below.
- **Constraints and security cautions:** Worktree-only writes, canonical read-only Python environment, CPU and labelled doubles; no Git writes, secrets, external network, installs, full suite or live inference.
- **What must not be repeated:** Timeout widening, wrong budget/profile fixes, sealed-evidence edits or hash rebinding.

### Configuration impact

Existing correction.service.support_timeout_seconds and correction.service.candidate_timeout_seconds, validated by CorrectionServiceSettings in src/image_correction/config.py and used by candidate_coordinator.py. Profiles: configs/dev.yaml, configs/r1-c06-three-route-evaluation.example.yaml and configs/external-vllm-omni-flux2-klein.example.yaml. Restore the candidate pipeline deadline after support assembly in both routes. No default, profile, resource, model, provider, path, concurrency or cleanup setting changes. Report accounting changes a protocol-bound reason allowlist only.

## Completion report

- **Work completed:** See the appended Attempt 1 completion report.
- **Result and evidence:** See the appended checks, mutants and reports.
- **Important changes and reasons:** See the appended implementation and deadline sweep.
- **Problems, risks and remaining work:** See the appended residual and acceptance limitations.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
The completed row-by-row audit is in the appended Attempt 1 report below.

An unclassified runtime literal, ignored configured field, hidden material default or missing override/failure test is a release blocker.

## Handoff

- **Current status:** PLANNING.
- **What was already done:** PM brief, RCA and attack catalogue were available before implementation; completion is below.
- **What the next agent must do:** See the completed four-label handoff below.
- **What must not be repeated:** Timeout widening, wrong budget/profile fixes, sealed-evidence edits or hash rebinding.

### Implementation plan

Trace both handoffs and API binding producers; patch only both route handoffs and the traced REVIEW allowlist entry; exercise the real pipeline with a fake clock and labelled assembly/provider doubles; test support expiry and HTTP caps; sweep deadline consumers and stop producers; run focused CPU tests (at most two workers), static checks, and 3-10 copied-source mutants; perform one exhaustive self-review and remove owned scratch. Record the PM documentation update at acceptance here (lean delivery).

Invariant: support receives context.support_deadline_monotonic; pipeline receives exactly context.deadline_monotonic, already bounded by the job and cleanup reserve. Unknown accounting reasons remain unprocessed. The CANCELLED producer contradicts the brief's REVIEW-only premise and is recorded as a residual, not added to the allowlist in this attempt.

## Attempt 1 completion report (2026-10-06)

- **Work completed:** Both candidate routes replace the assembled pipeline deadline with exactly `context.deadline_monotonic`. Gemini retains its existing logical edit-ID rewrite. Support requests and SAM timeout arithmetic remain unchanged. The report adds only the traced `candidate_outcome_not_retry_safe` REVIEW entry.
- **Result and evidence:** Implemented and ready for independent review in Windows CPU/contract scope. The eight-file delta selection passed **402 tests**, including hash-scope tests; the subsequent typing-only test deltas passed **8 route tests** and **4 HTTP cap tests**. All **6 targeted mutants were killed**. Ruff, format and Flake8 pass for the eight changed Python files. Strict mypy passes the three changed runtime files and the new regression file. Strict mypy on the four existing changed test files remains **67 baseline errors**, reproduced from HEAD with **zero added or removed diagnostics**. Consequently acceptance criterion 5 is not fully clean if it requires strict mypy of legacy test files; no suppression or unrelated typing repair was added.
- **Important changes and reasons:** The support assembly request still describes its own budget; the routes assign the separate candidate work budget only after composition. `CorrectionPipelineInput` validates finiteness and has no coupled deadline field. Composer callbacks capture diagnostics, edit input and cancellation, not a second pipeline deadline. Existing Gemini Work doubles now preserve the edit request when a deadline-only `model_copy` occurs.
- **Problems, risks and remaining work:** Independent reviews, PM acceptance/docs, merge and fresh qualification remain pending. The brief's REVIEW-only producer premise is false: a provider CANCELLED result can also emit `candidate_outcome_not_retry_safe` with job state CANCELLED (`candidate_coordinator.py:623-640`). Only REVIEW was added as requested; other traced gaps are recorded below. No claim of complete WP8 accounting for all stop classes, live inference, image quality, performance or release acceptance is made.

### Tracked attack and acceptance table

| Class / attack | Tracked test or trace | Result |
|---|---|---|
| Images Edit finishes after support, before candidate | `test_support_deadline_routes.py::test_pipeline_owns_candidate_deadline[after_support-images]`; real pipeline, labelled composer/editor/verification doubles, fake clock | Passed; automated checks reach result gate |
| Gemini finishes after support, before candidate | Same test `[after_support-gemini]` | Passed; automated checks reach result gate |
| Pipeline outlives candidate deadline | Same test `[after_candidate-images]` and `[after_candidate-gemini]` | Passed; `timed_out`, `deadline_exceeded`, detected before technical verification |
| SAM finishes at support deadline | `test_support_assembly.py::test_sam_finishing_at_support_deadline_is_refused` | Passed; receives 4-second remaining budget and exact support deadline, returns `support_deadline_expired` with no edit input |
| Equal support/candidate deadline | Route test `[equal-images]` and `[equal-gemini]` | Passed; deadline equality retained, normal completion |
| HTTP reviewed execution | `test_correction_api.py::test_reviewed_execution_caps_candidate_deadline_to_request` (4 cases) | Passed; min(request, existing work deadline); expired work refuses before claim/runner |
| Cancellation after support expiry | Route test `[cancel-images]` and `[cancel-gemini]`; existing route async cancellation/ownership tests in delta | Passed; cooperative cancellation wins, later verifiers skipped, owned calls cleared. New fake-clock tests exercise the real pipeline with an editor double; they do not simulate a live remote cancellation |
| Watchdog / cleanup reserve | Every route case asserts pipeline deadline equals context work deadline; coordinator trace `:419-456, :472-522`; existing coordinator deadline/cleanup tests in delta | Passed; no arithmetic, watchdog, resource gate or cleanup timeout changes |
| Served evidence scope | Entire `test_evidence_hash_scopes.py` within delta; source/scope crosswalk below | Passed; scope definitions remain correct, old qualification bytes become stale |
| Unsafe candidate stop accounting | `test_wp8_report.py::test_candidate_review_stop_accounting[candidate_outcome_not_retry_safe]` | Passed; REVIEW is processed; isolated accounting can complete with ground/selection present |
| Unknown stop reason | Same test `[unknown_stop_reason]`; `test_unknown_stop_reasons_remain_unprocessed` | Passed; generated unknown reasons across all outcomes stay unprocessed (Hypothesis default deterministic CI profile) |
| Base defect detection | M1/M2 each exercise both `after_support` and `after_candidate`; M5 exercises the accounting regression | Every selected test fails under its base-equivalent handoff/allowlist mutation |

### Deadline sibling sweep

Search scope: all `src/image_correction/*.py`, plus tests for the named readers. No new external API was introduced; the installed Pydantic `model_copy(update=...)` API is exercised by the delta. The coordinator is the only production writer of `CandidateExecutionContext`; the two named routes are its only support-deadline readers.

| Reader / producer | Verdict |
|---|---|
| `candidate_coordinator.py:94-95, :419-456` | Defines both clocks and writes support=min(work, start+support timeout), work=min(candidate, remaining job)-shutdown reserve. Unchanged authoritative budget source |
| `openai_images_correction_route.py:388-389` | Entry refuses an expired candidate or support budget; remains appropriate before assembly |
| Images route `:531-536` | SAM timeout uses remaining support budget; assembly request gets support deadline. Unchanged |
| Images route `:548-552` | Fixed: runner receives copied work with candidate deadline, exactly equal to context |
| `gemini_correction_route.py:259-260` | Same pre-assembly entry refusal; unchanged |
| Gemini route `:380-385` | Same remaining SAM/support budget; unchanged |
| Gemini route `:399-418` | Fixed: restore candidate deadline before preserving the existing edit-ID rewrite |
| Both route editor closures / capacity gates | Already use `context.deadline_monotonic` for dispatch, wait and adapter budgets; no support-clock read after composition |
| `support_assembly.py:271, :593-594, :637, :892` | Validate assembly deadline, cap SAM timeout, refuse late SAM result, propagate assembly deadline to SAM work. Unchanged |
| `support_assembly.py:1293` | Copies request deadline into generic pipeline input. Retained: the composer has no candidate context; both candidate consumers now assign their candidate deadline after assembly |
| `correction_composition.py:362` | SAM adapter forwards SAM work deadline; appropriate support-only propagation |
| `correction_composition.py:377-512` | Generic composer assembles support and returns a binding. Runner receives its argument; no callback rereads the assembled pipeline deadline |
| `correction_pipeline.py:150-159` | Input declaration and finite-value validation; no relation with another timeout field |
| Pipeline `:923` and visual invocation | Passes work deadline to bounded visual verification; now the candidate clock on both routes |
| Pipeline `:1263, :1288-1302` | Composite stop predicate checks only passed work deadline and cancellation |
| Pipeline `:1358` / execution-control checks | Edit, technical, visual and result-gate checks read only work deadline; no support-clock import/read |
| `correction_api.py:403-409` | Keeps min(envelope request timeout, existing registered work cap). It has no candidate/support context and cannot invent a different candidate budget. Test covers absent, shorter, longer and expired binding caps |
| `correction_gate.py:408` and API binding producers | Generic gated composer can preserve a caller-supplied execution deadline, but no production candidate-route binding is registered into `create_correction_app`. Routes call their runner directly; production durable HTTP jobs use `correction_jobs_api` and the coordinator. No demonstrated API support-clock leak; runtime API code unchanged |
| `correction_jobs_api` request deadlines | Separate request-operation limits, not readers of `CorrectionPipelineInput` or candidate support clocks; unchanged |

### Stop-reason sibling sweep

Traced producers: `candidate_coordinator.py`, `correction_jobs.py`, durable job runtime wrappers and the WP8 `outcome_for_state` / `_terminal_outcome` mapping. Findings below are accounting residuals, not silently admitted reasons. Unknown or mismatched outcomes remain fail closed.

| Coordinator reason (producer line) | Produced state / WP8 outcome | Accounting verdict |
|---|---|---|
| `candidate_routes_exhausted` (334, 404, 648) | needs_review / REVIEW | Already allowlisted |
| `cancellation_acknowledged` (347, 530, 786) | cancelled / CANCELLED | Already allowlisted |
| `job_deadline_exceeded` (354) | timed_out / TIMED_OUT | Already allowlisted |
| `candidate_route_authorization_required` (373) | awaiting_route_authorization | Nonterminal; WP8 can report dispatch interrupted, not a completed stop |
| `candidate_support_probe_failed` (391) | needs_review / REVIEW | **Mismatch:** allowlisted only under FAILED; REVIEW remains unprocessed |
| `candidate_route_unsupported` (415) | candidate_queued intermediate | Not a terminal completion; final route exhaustion is separately allowlisted |
| `candidate_deadline_unavailable` (429) | timed_out / TIMED_OUT | **Missing** |
| `candidate_deadline_exceeded` (537) | timed_out / TIMED_OUT | Already allowlisted |
| `candidate_cleanup_failed` (544) | needs_review / REVIEW | **Missing** |
| `candidate_outcome_ambiguous` (551) | needs_review / REVIEW | **Missing** (also produced by runtime wrappers) |
| `candidate_job_identity_mismatch` (558) | failed / FAILED | **Missing** |
| `composite_evidence_unbound` (579, 602) | needs_review / REVIEW, or awaiting_candidate_review / pending | **Missing** for terminal REVIEW; pending must remain unprocessed |
| `candidate_accepted_automatically` (615) | completed / COMPLETED | Existing completed-with-one-generation rule |
| `candidate_review_required` (621) | awaiting_candidate_review / pending | Intentionally unprocessed until candidate review |
| `candidate_support_mask_empty` (632-640) | needs_review / REVIEW | **Missing**; distinct empty-mask no-op review reason |
| `candidate_outcome_not_retry_safe` (634-640) | needs_review / REVIEW or cancelled / CANCELLED | REVIEW fixed; **CANCELLED remains missing**; disproves the brief's exclusivity premise |
| `candidate_rejected_by_gate` (659) | candidate_queued intermediate | Not a terminal completion; existing rejected-outcome rule is separately constrained |
| `candidate_accepted_by_review` (722) | completed / COMPLETED | Existing review-with-one-generation rule |
| `evaluation_candidate_not_production_eligible` (728) | needs_review; WP8 review layer remaps an accepted evaluation candidate to its named review reason | Accepted evaluation receipt handled by existing special rule; a raw REVIEW with this reason is **not allowlisted** |
| `placement_candidate_rejected` (735) | needs_review / REVIEW | **Missing** |
| `candidate_rejected_by_review` (741) | candidate_queued intermediate; WP8 reviewer maps rejection to REJECTED | Existing reviewed-rejection rule applies to WP8 receipt |

`correction_jobs.py` introduces only these additional named transition reasons: `cancellation_requested` (1147, nonterminal flag); `submission_recovered` (1794, queued, nonterminal); `interrupted_placement_fork` (1782, FAILED, missing); `incomplete_submission_recovered` (1796, FAILED, missing); `restart_after_ambiguous_work` (1808, REVIEW, missing). General `transition` and artifact persistence methods forward reasons from callers; they do not mint an implicit completion reason.

The runtime sibling wrapper additionally emits `candidate_coordination_failed` (1261, FAILED), `cancellation_cleanup_failed` (1363, REVIEW), `background_outcome_ambiguous` / `background_task_failed` (1387, REVIEW / FAILED), `planning_outcome_ambiguous` (1421, REVIEW), `planning_review_bundle_missing` (1113, FAILED), and `reviewed_replay_required` (1128, awaiting_plan_review, nonterminal). The named terminal reasons here are missing; `planning_requires_review`, `planning_no_op`, acknowledged cancellation and job deadline stops already have handling. No speculative catch-all was added. The PM should decide which separately traced residuals warrant another accounting assignment.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Support budget on both routes | `correction.service.support_timeout_seconds` | `CorrectionServiceSettings` strict positive finite float, <=3600; runtime configuration covers SAM end-to-end budget. Existing SAM request timeout maximum remains 600 | `configs/dev.yaml:1431`; `configs/r1-c06-three-route-evaluation.example.yaml:746`; external FLUX example `:540` | Route cases bind support at 104 vs candidate 110; equal case at 110; real assembly receives 4 seconds and refuses SAM at 104 | configurable |
| Whole candidate pipeline work budget on both routes | `correction.service.candidate_timeout_seconds` | Strict positive finite float <=7200; `config.py:5065-5068` checks support+slowest editor+cleanup floor; coordinator bounds remaining job and subtracts shutdown reserve | `configs/dev.yaml:1432`; C06 example `:747`; external FLUX example `:541` | Both routes assert work=110 exactly, pass at 105 after support=104, time out at 111; M1-M4 detect support reuse, absent cap or extension | configurable |
| Job upper bound / cleanup reserve | Existing `correction.service.job_timeout_seconds` and `correction.service.cleanup_timeout_seconds` (mapped to the coordinator attribute `shutdown_timeout_seconds` at `candidate_coordinator.py:1139`; corrected in attempt 2, T4b); no changed arithmetic or default | Positive finite bounded configuration; candidate coordinator selects min(candidate, remaining job)-shutdown | Same correction-service profiles, unchanged | Exact context equality in every route test; existing coordinator timeout/cleanup tests in 402-test delta | configurable |
| HTTP reviewed-execution cap | Existing `ReviewedCorrectionExecutionEnvelope.timeout_seconds` and registered work deadline; unchanged runtime | Envelope positivity / API ceiling; min(existing cap, request) and refusal if expired | Existing API protocol, no added profile setting | Four fake-clock cap cases, including expired work; preserves request and caller/job cap | protocol-bound |
| REVIEW terminal reason accounting | No deployment setting: fixed coordinator reason and `Outcome.REVIEW` map | Producer trace plus strict WP8 outcome/stage allowlist; no free-text inference | WP8 protocol / evaluation settings unchanged | Named stop completes isolated accounting; unknown stop and generated unknown reasons across all outcomes remain unprocessed; M5/M6 killed | protocol-bound |
| Runtime dictionary key `deadline_monotonic` | Existing `CorrectionPipelineInput` field | Existing finite-value model validator; trusted coordinator constructs context; no other coupled deadline field | Existing schema; no new default | Route equality assertions and all deadline mutants | protocol-bound |
| Test clocks, dummy endpoint/key, synthetic masks, statuses and numeric values | Test fixtures only | Labelled test doubles; no production use | Unit tests only | Exercised by focused CPU tests; no external request in new tests | test-only |

No model, format, endpoint, device, dtype, RAM/VRAM, worker, concurrency, batch, geometry, steps, guidance, strength, seed, retry, directory, warm-pool or lifecycle setting was introduced or changed. Runtime patch adds only the existing schema key and the producer-bound stop reason; no new numerical/material default or artifact/safety literal is retained.

### Evidence hashes and expected requalification

Scope crosswalk and exact before/after per-file SHA-256 values are in `.tmp/r3-t-reports/hash-scopes.json`. The same two route files change every listed top scope: Images Edit served micro-batch, Images Edit capacity-one, FLUX HTTP, Qwen HTTP and Gemini reference influence. Their manifests and scope membership remain unchanged and the scope tests pass. `wp8_evaluation.implementation_closure` hashes every package module, so the WP8 freeze changes for all three runtime files, including `wp8_report.py`.

SDXL/FLUX/Qwen service-only scopes and Qwen base scope do not contain these files; their direct hashes are unchanged. Historical reports/freeze files were not edited, rebound or requalified. At R3 integration, freeze the final source/config and run the required fresh route/served/Gemini qualifications and WP8 run according to PM authorization; do not reuse an old hash by relabelling it.

### Commands, reports and development checks

All commands ran from this worktree. The required canonical `.venv/Scripts/python.exe -s` was reused read-only because this worktree has no `.venv`. No main checkout source, configuration, run evidence or credential was inspected or modified. `TMP`/`TEMP`, bytecode/site settings, Ruff/Mypy caches and basetemps stayed worktree-local. `PYTHONPATH` points to this `src`; the `r3_origin` pytest plugin asserts package origin in the controller and each xdist worker. Mutation runs assert the copied `src` origin instead. Python 3.12.10 and pip 25.0.1 were confirmed; no install ran.

The temporary launcher set `PYTHONDONTWRITEBYTECODE=1`, `PYTHONNOUSERSITE=1`, `TMP=TEMP=<worktree>/.tmp/r3-t/env`, `RUFF_CACHE_DIR=.tmp/r3-t/ruff`, `MYPY_CACHE_DIR=.tmp/r3-t/mypy`, and appended the origin plugin directory to `PYTHONPATH`. Hypothesis uses the repository's project-local deterministic CI profile. Full command forms (replace `$PY` with the verified canonical interpreter):

```powershell
& $PY -s -m pytest -p r3_origin tests/unit/test_support_deadline_routes.py tests/unit/test_openai_images_correction_route.py tests/unit/test_gemini_correction_route.py tests/unit/test_wp8_report.py tests/unit/test_support_assembly.py tests/unit/test_correction_api.py tests/unit/test_candidate_coordinator.py tests/unit/test_evidence_hash_scopes.py -n 2 --basetemp=.tmp/r3-t/pytest-delta-valid -q --tb=short
& $PY -s -m pytest -p r3_origin tests/unit/test_support_deadline_routes.py -n 2 --basetemp=.tmp/r3-t/pytest-typed-tests -q --tb=short
& $PY -s -m pytest -p r3_origin tests/unit/test_correction_api.py -k caps_candidate_deadline -n 2 --basetemp=.tmp/r3-t/pytest-api-typed -q --tb=short
& $PY -s -m ruff check src/image_correction/openai_images_correction_route.py src/image_correction/gemini_correction_route.py src/image_correction/wp8_report.py tests/unit/test_support_deadline_routes.py tests/unit/test_gemini_correction_route.py tests/unit/test_wp8_report.py tests/unit/test_support_assembly.py tests/unit/test_correction_api.py
& $PY -s -m ruff format --check src/image_correction/openai_images_correction_route.py src/image_correction/gemini_correction_route.py src/image_correction/wp8_report.py tests/unit/test_support_deadline_routes.py tests/unit/test_gemini_correction_route.py tests/unit/test_wp8_report.py tests/unit/test_support_assembly.py tests/unit/test_correction_api.py
& $PY -s -m flake8 src/image_correction/openai_images_correction_route.py src/image_correction/gemini_correction_route.py src/image_correction/wp8_report.py tests/unit/test_support_deadline_routes.py tests/unit/test_gemini_correction_route.py tests/unit/test_wp8_report.py tests/unit/test_support_assembly.py tests/unit/test_correction_api.py
& $PY -s -m mypy src/image_correction/openai_images_correction_route.py src/image_correction/gemini_correction_route.py src/image_correction/wp8_report.py
# MYPYPATH=<worktree>/src;<worktree>/tests/unit for this new test typing check:
& $PY -s -m mypy --follow-imports=silent tests/unit/test_support_deadline_routes.py
git diff --check
```

Reports retained: `delta.log` (402 passed, 149.01 s), `typed-test-delta.log` (8 passed, 5.71 s), `api-type-delta.log` (4 passed, 2.01 s), `mutants.json` plus M1-M6 logs, runtime/new-test mypy logs, and `mypy-test-baseline.json` plus base/current diagnostics, all under `.tmp/r3-t-reports/`. The legacy-test comparison used `--follow-imports=silent --explicit-package-bases` with the applicable test directory, worktree `src` and worktree root in `MYPYPATH`, both on HEAD copies and current tests: 18 errors in API tests, 24 in support tests, 25 in Gemini tests, none in WP8 report tests; diagnostic multisets are identical.

| Mutant | Changed line / selected checks | Observed |
|---|---|---|
| M1 | Images handoff restores support instead of candidate; select `(after_support or after_candidate) and images` | 2 expected assertion failures; base-equivalent defect detected |
| M2 | Gemini handoff restores support instead of candidate; same Gemini selection | 2 expected assertion failures; base-equivalent defect detected |
| M3 | Images handoff removes deadline; select `after_candidate and images` | 1 expected assertion failure |
| M4 | Gemini handoff extends candidate by 100; select `after_candidate and gemini` | 1 expected assertion failure |
| M5 | Remove new REVIEW reason; select named unsafe-stop accounting case | 1 expected assertion failure; base allowlist defect detected |
| M6 | Substitute unknown reason in REVIEW allowlist; select unknown-stop accounting case | 1 expected assertion failure; fail-closed invariant detected |

Mutants used an owned copy of `src`, `-o pythonpath=<copied-src>`, controller/worker origin assertions, `-n 2`, per-mutant local basetemp and only the named test selection. All exited 1 for the intended assertion, not collection/import/setup errors. No original source revert or Git write occurred.

Development corrections: the initial synthetic Images executor needed its approved test-owned prompt counter, Gemini needed diagnostic mask data, and deadline detection occurs before technical verification rather than at EDIT. These fixture/assertion problems were corrected before the passing delta. A nonexistent composition test filename produced zero collected tests and was removed from the selection. Strict mypy first lacked the test-helper search path; correct paths then reproduced legacy errors and exposed one new callback parameter-name mismatch, which was fixed. Only affected tests were repeated after the typing changes. No runtime workaround, timeout widening or evidence rebinding was used.

### Single-pass self-review

| Dimension | Checked conclusion |
|---|---|
| Correctness and bug-class sweep | Both candidate consumers fixed; all support/work readers traced; API cap preserved; producer exclusivity contradiction and other stop gaps recorded |
| Edge/failure paths | Support expiry, equal clocks, candidate expiry, cancellation and expired HTTP binding tested; unknown accounting reasons remain blocked |
| Security/secrets and boundaries | No real secret, model, external network/GPU/install, main-source or sealed-evidence access; only canonical Python environment reused read-only |
| Evidence binding | Scope tests pass; five top scopes plus WP8 closure stale; historical bytes untouched |
| Configuration/literals | Audit rows cover both budgets, cap/reserve, fixed reason/key and test values; no default/profile change |
| Lifecycle and cleanup | Owned-call maps clear; existing async cancellation/cleanup tests pass; coordinator arithmetic and reserves unchanged; scratch cleanup recorded below |
| Tests and static checks | 402-test delta + affected typing deltas, six killed mutants, clean lint/runtime/new-test mypy; 67 legacy-test errors honestly retained |
| Documentation and acceptance | Code comments state the deadline boundary. Per lean delivery, PM updates `configs/README.md:286` and associated deadline/operator docs once at acceptance; proposed wording below. Independent review remains pending |

**PM documentation update:** Add at `configs/README.md:286`: "The support timeout bounds support assembly only. After assembly, editing, technical verification, deterministic composition, visual verification and the result gate use the coordinator's candidate work deadline, bounded by the remaining job deadline and its cleanup reserve." Keep existing profile floors and all profile values unchanged. No README/config schema text was found claiming the leaking behavior was intended.

**not_run:** Full suite; Linux tests; GPU/model/provider/cloud inference; performance or image-quality review; fresh served/HTTP/Gemini/WP8 qualification; external network; dependency installs; real credentials; independent review; PM acceptance docs/integration; commit and push. These are forbidden, unavailable locally or assigned to PM/reviewers. Old mutants outside the three changed runtime locations were not replayed (targeted mutation policy).

## Completed four-label handoff

- **Current status:** IMPLEMENTED, ready for independent review in Windows CPU/contract scope. Not release-qualified. Strict legacy-test typing gate remains unclean (67 HEAD-reproduced errors, zero new diagnostics); PM must explicitly resolve acceptance criterion 5's intended scope rather than assume a fully green changed-test mypy gate.
- **What was already done:** Two route handoffs fixed, requested REVIEW reason added, tracked attack table and deadline/stop sweeps recorded, 402-test delta and affected typing deltas passed, six mutants killed, configuration audit and hash-scope crosswalk completed. All changes remain uncommitted on `r3-deadline-20261006`.
- **What the next agent must do:** Review this exact delta and the residual accounting table; decide separately on CANCELLED and other missing stop pairs; resolve baseline test-typing acceptance; update operator/config docs at acceptance; freeze final integration bytes and obtain fresh authorized qualification for affected top scopes/WP8. PM alone commits and integrates.
- **What must not be repeated:** Do not alter candidate arithmetic, timeout floors, profiles or sealed evidence; do not widen support timeouts, rebind old hashes or run live/full-suite work here; do not relabel labelled doubles as inference; do not replay unrelated mutants or repeat successful checks on identical bytes; do not touch main or make Git writes from this worktree.

### Cleanup and final local state

Removed 208 owned per-test roots, the copied-source/type-baseline trees, pytest basetemps, redirected temp root, tool caches and Hypothesis scratch. Ownership of test roots was matched to the 402 collected test IDs, not inferred from creation time. Verified every resolved deletion target stayed inside this worktree `.tmp`, and refused reparse points before recursion. Reclaimed 226,162,962 bytes (215.69 MiB). Kept only small cited reports and the eight-Python-file SHA-256 manifest under `.tmp/r3-t-reports/`; cleanup details are in `cleanup.json`. The additional 58 UUID registry roots were traced to `tests/registry_authority_fixtures.py:148` (the test-only `review_registry` helper exercised by this task) and removed after the same containment/reparse checks. Unknown test roots left: 0. No model, environment, real credential, run ledger or sealed evidence was deleted. No owned test server, worker or mutation subprocess remained running at handoff.

Final Git state: three runtime files, four existing test files and this task file modified; `tests/unit/test_support_deadline_routes.py` is new and untracked. No staged changes, commit, push or Git mutation. The final static API-only recheck passed after the callback typing correction; earlier clean results for unchanged files were reused. `git diff --check` is rerun after this final task-text update.

## PM triage after review round 1 (2026-10-06)

Reviews: fresh Sol 6.1 (`.tmp/r3-deadline-io/review-sol.md`, NOT READY) and Opus 5.5 (`.tmp/r3-deadline-io/review-opus.md`, READY with P3s). This is review round 1 of at most 2 (decision 130). The merged, deduplicated list below is the complete scope of attempt 2.

### T1 (P2, reproduced by Sol F1; Opus N2 reasoned the same gap as acceptable; PM sides with the reproduction)

- **Bug class:** a deadline boundary is lost when a work object moves between stages with distinct budgets. Support assembly has no completion-time deadline guard, so READY support that finished after `support_deadline_monotonic` now reaches the editor under the candidate deadline.
- **Sibling forms (all in scope):** visible-region support after SAM, host-subregion support, approved placement (no SAM), global support (no SAM), and frozen-preview / plural assembly (`support_assembly.py:603-637, :643-865, :398-451`).
- **Required invariant (fail closed, allowlist):** no `CorrectionPipelineInput` with `support_status == READY` and a non-null `edit_request` leaves the assembler when the clock is at or past `request.deadline_monotonic`. Such work becomes `NEEDS_REVIEW` / `support_deadline_expired` with no edit request. Enforce it at one choke point that every READY return passes through (for example `_pipeline_input` or a single completion guard used by every READY return), not per branch.
- **PM scope decision:** the brief's scope is expanded to `src/image_correction/support_assembly.py` for this guard only (PM-approved; it is already in the same evidence scopes as the route modules, so the planned requalification covers it). Do not widen any timeout and do not restore the support cap on the whole pipeline. Timely support keeps the candidate deadline for later stages.
- **Tests:** one regression per sibling form using the real assembler and a logical clock that crosses the support deadline in the assembly tail (Sol's `assembly-tail-probe.txt` in `.tmp/review-sol-reports/` shows the method), asserting `NEEDS_REVIEW` / `support_deadline_expired`, no edit request and zero editor calls through the real pipeline; plus a timely-support control case that still reaches the editor. Add a Hypothesis property over clock offsets around the boundary (before, equal, after) for the guard.

### T2 (P3, Opus P3-1)

Pin that the stored pair (CANCELLED, `candidate_outcome_not_retry_safe`) stays unprocessed in WP8 accounting, so a future allowlist edit cannot admit it silently. Sol R1 confirmed the coordinator emits it for CANCELLED.

### T3 (P3, Opus P3-2)

Route tests (both routes) for the paths without an edit request: support refused, and the clock between the support and candidate deadlines. They must pin the outcome shift recorded in T4.

### T4 (documentation, no attempt cost)

- Opus N1: a support refusal run after the support deadline now reports `needs_review` / `support_deadline_expired` instead of pipeline `timed_out` / `deadline_exceeded`. Record it in the completion report; the PM adds it to `configs/README.md` at integration.
- Sol N1: the audit row at line ~273 names `shutdown_timeout_seconds` as a setting. The configured path is `correction.service.cleanup_timeout_seconds` (mapped at `candidate_coordinator.py:1139`). Correct the audit row.

### PM resolutions (no implementer work)

- Sol N2 (67 legacy test mypy diagnostics, identical on the base): acceptance criterion 5 means no new diagnostics in the CI mypy scope plus clean new files. The legacy diagnostics are a recorded residual.
- Opus N4 ("Safety-bound" comment vs `protocol-bound` audit class): PM aligns the comment wording at integration.
- Opus N5 (HTTP reviewed execution would inherit a support cap if ever wired to the gate) and Sol R1's table of other missing stop reasons: R3 residuals, not in this task.
- Leftover `.tmp/tests/visual-registry-*` folders: the worktree is removed by the PM after merge; no agent deletes shared folders by timestamp.

## Attempt 2 completion report (2026-10-06, Claude Sonnet 5.5, tier 2, Claude-only mode)

Scope: PM triage T1-T4 only, review round 1 of 2. Codex hit its usage limit before making any edit, so this is the first real attempt-2 run. Branch `r3-deadline-20261006` from `7206f4a`; nothing committed.

- **Work completed:**
  - **T1 (P2).** `support_assembly.py`: `assemble_correction_pipeline_input` is now a thin public wrapper over the unchanged body, renamed `_assemble_support`. After the body returns, one completion guard refuses READY work that carries an edit request when `monotonic() >= request.deadline_monotonic`. It rebuilds the work through the validated constructor (`_expired_support_input`) as `NEEDS_REVIEW` / `support_deadline_expired` with `edit_request=None`, `diagnostic_support_mask_png=None` and no support envelopes; job, plan, config, requirements, preservation, strategy, deadline and preview identity are kept. Every READY return (visible, host subregion, approved placement, global, frozen preview and plural) passes through the wrapper, so there is no per-branch check. The clock is the assembler's own injected `monotonic` parameter (default `time.monotonic`), the same source as its SAM deadline checks. No timeout was widened and the support cap is not on the pipeline: timely support still reaches the editor under the candidate deadline.
  - **T2 (P3).** `test_wp8_report.py`: pins (CANCELLED, `candidate_outcome_not_retry_safe`) as unprocessed, with its accounting verdict. A pinned independent copy of the terminal-stop table is compared with `_TERMINAL_STOPS`, plus the cross product of every allowlisted reason with every outcome (only the owning outcome closes the row).
  - **T3 (P3).** `test_support_deadline_routes.py`: the route setup became a shared helper (the existing test is unchanged in meaning). New cases for both routes cover a support refusal and an unsupported editor route with no edit request, run between the support and candidate deadlines. They pin the outcome shift below and kill the "restore the candidate deadline only when an edit request exists" mutation on each route.
  - **T4 (documentation).** Outcome shift and audit-row correction below.
  - **Attempt-1 regression found and fixed (test only).** `tests/unit/test_openai_images_production_and_geometry.py::_probe_edit` used a stand-in composer with `work=None`, which crashed on the attempt-1 `binding.work.model_copy(...)` handoff (`AttributeError`, 5 tests). Neither review delta included this file (review miss, not an implementer fault). The stand-in now returns a real synthetic `pipeline_input()`; runtime untouched.
- **New tests** in `tests/unit/test_support_deadline_completion.py` (18): real assembler, real `CorrectionPipeline`, labelled SAM and editor doubles, and a logical clock that jumps after assembly's real mask work (Sol's method). Per sibling form: an expired tail gives `NEEDS_REVIEW` / `support_deadline_expired`, no edit request, no mask or envelopes, the expected SAM call count, zero editor calls through the real pipeline on the candidate deadline, and pipeline result `NEEDS_REVIEW` / `SUPPORT`. Timely control per form: READY, support deadline kept in the work, and the editor runs once at a clock past the support deadline. Also: boundary (-0.001, 0, +0.001), no-deadline inactive, edit-free no-op unaffected, identity preserved on refusal, and a Hypothesis property over (form, offset around the boundary, including exactly zero): READY with an edit request implies clock < deadline, and refusal implies a zero-call editor.
- **T4a, outcome shift (for `configs/README.md` at integration).** A support refusal that is returned after `support_deadline_monotonic` (assembly overran) used to finish as pipeline `timed_out` / `deadline_exceeded` (stage PLAN) because the pipeline carried the support cap. It now finishes as `needs_review` / `support_deadline_expired` (stage SUPPORT), or `unsupported` with its own reason. The job still ends `needs_review` with `candidate_outcome_not_retry_safe`; only the persisted candidate report is more accurate. Pinned by `test_support_refusal_without_an_edit_request_reports_its_own_reason` (4 cases). Proposed doc wording, to go with the attempt-1 line for `configs/README.md:286`: "A support result that completes after the support deadline is refused as `support_deadline_expired` (needs review) and never reaches the editor; a refusal produced after that deadline keeps its own support reason instead of reporting a pipeline timeout."
- **T4b, audit row correction.** The attempt-1 audit row "Job upper bound / cleanup reserve" named `shutdown_timeout_seconds` as a setting. The configured path is `correction.service.cleanup_timeout_seconds`, mapped to the coordinator attribute at `candidate_coordinator.py:1139`. The row above is corrected in place.

### T1 sibling sweep (bug class: a deadline boundary is lost when a work object moves between stages with distinct budgets)

| Form or reader | Verdict |
|---|---|
| Visible region after SAM; host subregion; approved placement (no SAM); global (no SAM); frozen preview / plural | Sol reproduced the first four; all five are now one test table and the guard fires for each |
| Edit-free READY (unchanged plan) | Not guarded on purpose: no editor can run, so there is no support budget to protect. Pinned by a test; mutant Q3 kills a widening |
| Non-READY returns (`NEEDS_REVIEW`, `CONFLICT`, `UNSUPPORTED`) | Already refusals; pass through unchanged |
| SAM-time checks in `_resolve_regions` (before and after the SAM call) | Unchanged; `test_sam_finishing_at_support_deadline_is_refused` still passes |
| Other callers of the public assembler: `correction_composition.py:426` (composer), `reviewed_authorizations.py:769`, `correction_review_operator.py:788` | All use the public wrapper, so the guard applies. The operator request has `deadline_monotonic=None` (inactive); the others carry the authorization's support deadline (now honoured). Their suites pass |
| `create_support_preview` / `support_preview.py` deadline checks | Own checks, publish no work object; unchanged |
| Route handoffs (both routes) | Candidate deadline restored only after assembly; timely work keeps it; refusals are no-edit work (T3 tests) |
| Pipeline stage readers, `correction_api.py:403-409` | As recorded in attempt 1; no support-clock reader exists |

### Checks (CPU, Windows, unit / mock_contract)

Interpreter `.venv\Scripts\python.exe -s` (read-only reuse), `PYTHONDONTWRITEBYTECODE=1`, `PYTHONNOUSERSITE=1`, TMP/TEMP/basetemp and ruff/mypy caches under `.tmp\a2`, `PYTHONPATH=<worktree>\src`. A local pytest plugin (`-p a2_origin`) asserted that `image_correction.__file__` is under the worktree `src` (the copied `src` for mutants). Never more than `-n 2`.

| Check | Command (from the worktree root) | Result |
|---|---|---|
| New file | `pytest -p a2_origin tests/unit/test_support_deadline_completion.py -n 2` | 18 passed |
| Delta of 24 files | `pytest -p a2_origin` on: test_support_deadline_completion, test_support_deadline_routes, test_wp8_report, test_support_assembly, test_support_preview, test_support_preview_attempt2, test_support_preview_attempt2_operator, test_missing_object_placement, test_reviewed_placement_authority, test_reviewed_placement, test_reviewed_fork, test_reviewed_authorizations, test_reviewed_authorization_bindings, test_composite_pipeline, test_composite_transforms, test_correction_gate, test_visual_composition, test_evidence_hash_scopes, test_openai_images_correction_route, test_gemini_correction_route, test_openai_images_production_and_geometry, test_r1_local_routes, test_correction_review_operator, test_correction_production (all `tests/unit/<name>.py`), `-n 2` | 4413 passed, **5 failed** (all in the geometry file, the attempt-1 stand-in composer described above), 206.6 s; log `.tmp\a2-reports\delta.log` |
| Fixed files re-run | `pytest -p a2_origin tests/unit/test_support_deadline_completion.py tests/unit/test_support_deadline_routes.py tests/unit/test_openai_images_production_and_geometry.py -n 2` | 56 passed (the five failures are gone) |
| Ruff, format, flake8 | `ruff check`, `ruff format --check`, `flake8` on `support_assembly.py` and the four changed test files plus the new file | clean |
| mypy runtime | `mypy src/image_correction/support_assembly.py` | no issues |
| mypy new test | `mypy --follow-imports=silent --explicit-package-bases tests/unit/test_support_deadline_completion.py` (`MYPYPATH=<wt>\src;<wt>`) | no issues |
| mypy edited tests | routes and `test_wp8_report.py` with `MYPYPATH=<wt>\src;<wt>\tests\unit` | no issues. The geometry file shows 3 errors at line 188, unrelated to this change. The legacy-file residual from attempt 1 (67 diagnostics) was not re-measured |
| `git diff --check` | | clean (only the CRLF note for the task file; this file is now written with LF) |

### Mutants

Copied `src` under `.tmp\a2\mut`, `-o pythonpath=<copy>`, origin asserted, focused tests only, `-n 2`. Logs: `.tmp\a2-reports\Q*.log`.

| Mutant | Change | Result |
|---|---|---|
| Q1 | guard never fires (base-equivalent for the assembler) | killed, 8 failed |
| Q2 | `>` instead of `>=` | killed, 2 failed |
| Q3 | guard also touches edit-free READY | killed, 1 failed |
| Q4 | refusal keeps the edit request | killed, 8 failed |
| Q5 | refusal keeps the diagnostic support mask | killed, 5 failed |
| Q6 | guard reads `time.monotonic` instead of the injected clock | killed, 7 failed |
| Q7 | guard without the `deadline is not None` check | killed, 2 failed |
| Q8 | Gemini route restores the candidate deadline only when an edit request exists (Opus M2) | killed, 2 failed |
| Q10 | Images route, same mutation | killed, 2 failed |
| Q9 | CANCELLED pair admitted to the allowlist (Opus M1) | killed, 2 failed |

Q1 and Q6 were replayed after the typing edit of the new test; the others ran once on the final bytes of their test file (the later edits changed only type annotations and where the original `combine_masks` is imported).

### Configuration impact and audit (rows changed or added by attempt 2)

Impact: no new setting, default or profile value. `correction.service.support_timeout_seconds` keeps the meaning "bounds support assembly", now also at its completion; `candidate_timeout_seconds` keeps bounding the pipeline.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Support completion deadline | `correction.service.support_timeout_seconds` to `SupportAssemblyRequest.deadline_monotonic` (routes pass `context.support_deadline_monotonic`) | Strict positive finite float, <= 3600 (existing); request `__post_init__` finiteness check | `configs/dev.yaml:1431`, C06 example `:746`, external FLUX example `:540`, unchanged | `test_support_deadline_completion.py` with support 104 vs candidate 110 (non-default pair): expired, timely, boundary and property cases; `test_pipeline_owns_candidate_deadline` | configurable |
| Inclusive boundary `clock >= deadline` | none (mirrors the existing SAM checks) | n/a | n/a | `test_the_completion_boundary_is_inclusive`; mutant Q2 killed | safety-bound |
| Reason code `support_deadline_expired` | none; existing wire reason already emitted by the SAM checks | existing registry-id validation | n/a | every refusal test asserts it; no new literal | protocol-bound |
| Injected clock (`monotonic` parameter, default `time.monotonic`) | none; existing parameter | n/a | n/a | tests inject a logical clock; mutant Q6 killed | protocol-bound |
| Cleanup reserve (T4b correction) | `correction.service.cleanup_timeout_seconds` (coordinator attribute `shutdown_timeout_seconds`, `candidate_coordinator.py:1139`) | `StrictFloat`, `gt=0`, `le=600`, smaller than the request cap (`config.py:3777`) | unchanged | existing coordinator cleanup tests | configurable |
| Expected terminal-stop table, clock values, deadlines 104/110, masks, statuses | test fixtures only | n/a | n/a | exercised by the new tests | test-only |

Literal scan of the runtime diff: the only added runtime literal is the existing reason string above; no number, path or deployment default.

### Evidence scopes

`support_assembly.py` joins the changed set. It is a member of the same shared implementation tuples as the route modules: `images_edit_served_evidence.py:276`, `qwen21_qualification.py:355` (HTTP files), `flux2_private_http.py:275` and `gemini_reference_smoke.py:311`. So no new top scope becomes stale beyond the five listed in attempt 1 (Images Edit served micro-batch and capacity-one, FLUX HTTP, Qwen HTTP, Gemini reference influence) plus the WP8 implementation closure. Source hash of `support_assembly.py`: base `c1ee56e4617d...`, now `7b0c4944878b...`. `test_evidence_hash_scopes.py` passes in the delta. `MANIFEST.json` lists an older hash for this file (`83e04fbb...`), already stale before this change; the PM decides whether that inventory is refreshed. Nothing was rebound or requalified.

### Single-pass self-review

| Dimension | Conclusion |
|---|---|
| Correctness and class sweep | One guard on the single exit; five forms in one table; edit-free and refusal paths pinned; both routes' no-edit handoff pinned |
| Failure paths | Refusal drops mask, envelopes and edit request; identity preserved; boundary inclusive; no-deadline inactive |
| Security and secrets | No credential, network, GPU, install or `.secrets` access; no authorization change; the refusal only narrows what reaches an editor |
| Evidence binding | Scope lists unchanged in shape; hashes stale as stated; no evidence edited |
| Configuration and literals | Table above; no new setting or default |
| Lifecycle and cleanup | No process or resource started; cancellation and cleanup code unchanged |
| Tests and static checks | Counts above; ten mutants killed; one attempt-1 test regression repaired |
| Docs | Wording for the PM above; no repository doc edited (lean delivery) |

**not_run:** full suite; Linux; GPU, model, provider and cloud inference; performance and image quality; fresh served, HTTP, Gemini and WP8 qualification; external network; installs; real credentials; independent re-review of this delta; commit and push. The Hypothesis `explore` profile was not run (default derandomized `ci` profile only). Attempt-1 mutants M1-M6 were not replayed (their lines are unchanged).

### Cleanup

Removed 331 per-test roots under `.tmp\tests` (49,838,770 bytes) that this attempt created. They were matched by the digest of a collected node ID (project temp roots) or the `visual-registry-` helper pattern, and created after `.tmp\a2` existed, with reparse points refused. 90 older roots from earlier attempts and reviewers were left. Then `.tmp\a2` (copied sources, caches, basetemps, plugin, scripts) was deleted; only `delta.log` and the mutant logs remain under `.tmp\a2-reports`. No process, server or GPU allocation was started or left.

## Attempt 2 handoff

- **Current status:** IMPLEMENTED for T1-T4, ready for the round-2 delta review (decision 130: at most two rounds). Not release-qualified.
- **What was already done:** The completion guard is in `support_assembly.py` (public wrapper plus `_expired_support_input`); a five-form regression table, a boundary property, the T2 and T3 tests, the attempt-1 stand-in fix, ten killed mutants, audit rows, the evidence-scope update and cleanup. Everything is uncommitted on `r3-deadline-20261006`. Changed files: `src/image_correction/support_assembly.py`; tests `test_support_deadline_completion.py` (new), `test_support_deadline_routes.py`, `test_wp8_report.py`, `test_openai_images_production_and_geometry.py`; this task file.
- **What the next agent must do:** Review only the delta since `7206f4a` (the guard, the five forms, the two new route cases, the table test, the geometry stand-in). PM: add the T4 wording to `configs/README.md` at integration, align the "Safety-bound" comment (Opus N4), decide on `MANIFEST.json`, record the residuals (Opus N5, other missing stop reasons, 67 legacy-test mypy diagnostics), then freeze and requalify the affected scopes at the R3 merge.
- **What must not be repeated:** Do not move the support cap back onto the pipeline or widen any timeout; do not add per-branch deadline checks in the assembler (the single wrapper is the invariant); do not rebuild the refusal with `model_copy` (it skips validation); do not replay M1-M6 or re-run the 4400-test delta on identical bytes; do not delete `.tmp\tests` roots by timestamp alone.
- **Lessons learned (for the PM to append):** (1) A change to a shared handoff needs every test double standing in for the changed collaborator found by grep (`work=None` doubles), not only the files near the change. (2) A deadline guard belongs at the one exit of the function that produces the work object; per-branch checks miss the tail and the no-SAM paths.

## PM acceptance (2026-10-06)

Round 2 (delta) reviews of attempt 2 (`5bf6376`, Sonnet 5.5, Claude-only mode because Codex hit its usage limit): fresh Opus 5.5 READY (`.tmp/rv2-opus-reports/review.md`), fresh Sonnet 5.5 READY (`.tmp/rv2-sonnet-reports/review.md`). Canonical delta run on these bytes: 24 files, 4418 passed, 0 failed (`-n 2`, Windows CPU). Opus probe: all six support forms refused at and after the support deadline with the real assembler and the real default clock; zero editor calls; cancellation still wins. Explore-profile property: 2,000 examples passed.

**Accepted.** Integration items for the PM at the R3 batch merge (no new attempt):
- Test gap (both reviewers, P3): no test builds READY work with non-empty `support_envelopes` or a frozen-preview hash, so mutants that keep envelopes or drop the preview hash on refusal survive. Add an interaction/plural case with an approved envelope and run the identity assertion over every form.
- Optional hardening (Opus N2): refuse when the clock reading is not finite.
- Wording: the authorization validation callers carry no support deadline (`correction_review_operator.py:763` stores `deadline_monotonic=None`), so the guard is inactive there; the audit row's `config.py:3777` citation should be `config.py:4117` and `:4182`; align the "Safety-bound" comment (round-1 Opus N4); add the outcome-shift sentence to `configs/README.md`.
- Residuals: round-1 Opus N5 (HTTP reviewed execution cap) and Sol R1's other missing stop reasons; legacy test mypy diagnostics (base-identical).
- Requalification of the Images Edit served, FLUX HTTP, Qwen HTTP and Gemini reference-influence scopes after the batch merge.
