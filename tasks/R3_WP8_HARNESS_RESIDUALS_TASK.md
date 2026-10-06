# R3-W: WP8 harness row-level refusal classification (decision 151, R3 batch)

## Assignment

- **Implementer:** Codex GPT-6.1 Sol, effort high, tier 2. It is an evaluation-harness classification fix. It is not security, authorization or lifecycle work, so it is not high-risk. Review: one fresh Sonnet 5.5 (`sonnet-qa-high`, cross-family).
- **Branch and worktree:** `r3-wp8-resid-20261006` at `.tmp/worktrees/r3-wp8-resid`, based on `main`. It merges in the R3 batch after the R2 push (decision 146), never before. `wp8-final-q` is running on `main`; nothing here touches `main`.
- **Objective:** a refusal that belongs to one row must end that row with a precise reason code and let the phase continue. Only true infrastructure failures may stop a phase.

## Evidence (wp8-final-e, recorded in `tasks/R2_FINAL_GPU_PHASE_E_TASK.md` and `tasks/STATUS.md`)

1. **Execute, SDXL vi-mug (row `diagnostic--vi-mug--N--sdxl-images-edit`).** The SDXL Images Edit listener refused the Vietnamese instruction with HTTP 422 `prompt_too_long`. Correction stored the reason as `openai_images_server_code_prompt_too_long`. The harness recorded `watchdog_triggered` / `telemetry_unavailable` with 0 steps. The editor's generation counter advanced before the refusal, so the watchdog read the telemetry as inconsistent. The whole SDXL execute phase then stopped (`phases/125-phase-stop.json`, `reason_code: watchdog_triggered`), and six rows got no receipt.
2. **Candidate review, C06 FLUX accept.** `CandidateCoordinator.review_candidate` refused the accept with `COMPOSITE_EVIDENCE_UNBOUND`, because the report declares `deterministic_composite` but a global edit has no composite. The API returned HTTP 409 `candidate_review_conflict`. `wp8_live.py` near line 2124 wraps every `JobsApiError` as `InfrastructureStopError(JOB_STATUS_UNAVAILABLE, "the candidate review was not acknowledged")`, so the whole review phase stopped and 15 later rows were not reached.

Read the code paths first: `src/image_correction/wp8_live.py` (`_watch`/dispatch loop near lines 1395-1445, `_candidate_outcome`, the review POST near 2100-2150), `wp8_live_runtime.py` (`Watchdog.observe`/`finalize`), `wp8_live_io.py` (reason constants), `correction_jobs_api.py` (409 mapping near 891) and `candidate_coordinator.py` (703-709).

## Required behaviour

1. **Stated invariant (an allowlist, fail closed).** A failure is row-level only when request-local, durable evidence proves it: the failing row's own job, read back from the store, is terminal with a stored reason code from a closed allowlist of editor input refusals, or the review POST for that row returned a typed, non-retryable conflict code from a closed allowlist. Everything else (transport errors, unreadable status, a vanished job, 5xx, unknown codes, a 409 that is retryable or stale-ETag) stays an `InfrastructureStopError`. Name both allowlists as module constants with a comment giving their source.
2. **Execute.** When the child job is terminal with an allowlisted editor refusal (at least `openai_images_server_code_prompt_too_long`; check the sibling 422 codes the listeners emit, such as `reference_too_large`, `reference_size_not_multiple`, `reference_geometry_mismatch`, and include only codes that are input refusals), the row outcome is `failed` with a precise reason (for example `editor_input_refused` plus the stored code), not `watchdog_triggered`. The watchdog must not override a stored terminal refusal. A genuine watchdog trigger on a still-running job keeps today's behaviour, including the cancel path. The phase continues to the next row. The step baseline rules from `61eecac` stay unchanged: a refused row never calibrates the baseline.
3. **Candidate review.** An allowlisted 409 (at least `candidate_review_conflict` caused by a non-waivable integrity refusal) settles the row with a durable receipt such as `review_refused` and the service code, leaves the job untouched, and lets the phase continue. A stale-ETag or concurrency 409 stays an infrastructure stop. Confirm from `correction_jobs_api.py` which error bodies distinguish the two; if the body cannot distinguish them, fail closed and report it.
4. **Report and resume.** The new reason codes must flow into `wp8_report.py` (tables and counts) without breaking existing reports; old run directories must still load. A resumed phase must skip rows settled this way, and must not re-POST or re-dispatch them.
5. **Tests.** A tracked test table covering: the vi-mug replay shape (counter advanced, terminal refused job); each allowlisted code; a non-allowlisted code staying an infrastructure stop; transport error and 5xx staying a stop; the C06 409 shape; a stale-ETag 409 staying a stop; resume skipping a refused row; the report rendering. Add a Hypothesis property: for any stored reason code outside the allowlist, the outcome is never a row-level refusal. Targeted mutants: 3-6, on changed lines only.
6. **Bug-class sibling sweep (decision 130).** List every other `InfrastructureStopError` raise in `wp8_live.py` and classify it as `infrastructure` (keep) or `row-level` (convert, with evidence). Convert only those with request-local proof; record the rest.

## Rules

- Canonical `.venv`, read-only: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` set to this worktree's `src`. Assert the `image_correction` import origin.
- TEMP, TMP and caches go under the worktree's `.tmp/r3wp8/`.
- No installs, network, GPU, live services, credentials or `.secrets/` access, full suite, commits or pushes. Do not read or write `runs/` on `main` except to read the cited `wp8-final-e` receipts as fixtures (copy only tiny excerpts into test fixtures, never images).
- Do not edit `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md` or `tasks/IMPLEMENTATION_PLAN.md`.
- **Tests to run:** only the test files that import a changed module, with `-n 2 -p no:cacheprovider --no-cov` and the basetemp under `.tmp/r3wp8/`.
- **Static checks:** ruff check and ruff format on `src tests scripts`, flake8 on `src tests`, and mypy.
- Clean up your scratch at the end; keep only the small reports you cite.

## Configuration impact

None expected. The allowlists are protocol-bound (they name wire codes emitted by this project's services). No new setting. If one turns out to be a deployment choice, stop and report it.

## Handoff

Append "Attempt 1" here with: the result, the invariant, the sibling sweep table, the checks table and mutants, the hash-scoped files changed (WP8 implementation closure covers all `src`; list any evidence hash scope file touched), the Configuration audit (literal classes), not_run, and the four labels.
