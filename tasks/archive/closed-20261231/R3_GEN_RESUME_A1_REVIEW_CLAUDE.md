> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-RESUME a1 review (Claude Opus 5.5, effort high)

- **Reviewer:** `opus-review-genresume` (QA, `opus-qa-high`), single-pass first review (decision 112).
- **Diff:** `c68703e8..243d3fbf`, 25 files; read in full: store, ledger, config, `generation_resume.py`, pipeline, runtime, five profiles, `configs/README.md`, inventories, golden digests, all four new test files.
- **Scratch:** `.tmp/r3-gen-resume-review/tree` (allowlisted copy: `src tests prompts configs contracts scripts` + `pyproject.toml`), about 23.5 MB, removed after the run. Kept: the probe source `.tmp/r3-gen-resume-review-probes.py` (copy it to `tests/unit/` to replay).

## Verdict

**FAIL (one P2).** Under `interruption_policy: resume`, the GEN-GEMINI-WIRING `cloud_generation` record of charged hosted calls is never made durable, so a resumed hosted job ends without it. Everything else holds: the fail-closed allowlist, binding re-verification, single claim, 246 (a)-(d), the 253 mapping, no hosted re-send, Claude day-cap accounting, profiles at `fail`, the inventories and the evidence scopes. The fix is small and local (see F1).

## Findings

| # | Sev | File:line | Exact input or command | Observed vs expected | Minimal fix | Proof | Bug class / sibling sweep |
|---|---|---|---|---|---|---|---|
| F1 | **P2** | `src/image_correction/generation_pipeline.py:1686` (`_save_progress` merges only `{"progress": ...}`), `:2129-2143` (`_run` resume-stop returns before any write), `:1031` (`cloud_generation` lives only in `run.record`) | Probe `test_review_probes.py` (copied tree, slot limiter): `RecordingHosted(Hosted)` registers an entry through `context.cloud_record` exactly like `_generate_hosted`. `crash(at="generate2", seed=40)` under `resume`, then `restart`. Control: the same stop under `fail`. | **Observed:** `fail` gives `failed`, `cloud_generation` = `['completed', 'interrupted']`. `resume` after the stop gives `generating`, `[]`. The resumed terminal is `completed_unverified`, caps `['n_incomplete']`, `cloud_generation` = `[]`, and it still delivers the two candidates of the charged first call. **Expected (GEN-GEMINI-WIRING F1, kept by this brief):** "every call that may have reached the provider leaves a durable `cloud_generation` record on every terminal". The resumed job's final record must hold both entries (finished, interrupted). | (1) `_save_progress`: when `"cloud_generation"` is in `run.record`, also merge it (and `generator_errors`) in the same `merge_record`, so every finished call is durable at its post-call save. (2) `_run`, resume-stop branch: before `return`, do a best-effort fenced `_merge` of `cloud_generation` / `generator_errors`, so a graceful stop keeps the in-flight entry as `fail` does. (3) Pin it with a hosted-double test like the probe. A hard kill still loses only the in-flight entry's counters; its `progress.cloud_calls` `dispatching` marker stays the durable proof. | reproduced (`AssertionError: assert 0 == 2`) | **Class:** evidence held only in `run.record` between transitions, persisted only by the terminal write that the resume path skips or replaces with `job.record`. **Sweep:** `cloud_generation` (P2, charged-call evidence); `generator_errors` (`:2616`, `:2668`, `:2671`; same loss, diagnostic only); `resume_artifacts` (`:1637`; safe, persisted by the next transition before it is needed); `generation`, `prompt`, `licence`, `caps`, `retrieval` (set before a transition; safe); `ranking`, `automatic_passes` (set before the selection or terminal write; a stop re-verifies; safe). |

### Non-blocking notes (no named wrong result, or P3 / docs)

| # | Kind | Where | Note |
|---|---|---|---|
| N1 | docs (P3, PM at integration) | `configs/README.md:368` | Still says "`resume` is refused at load until GEN-RESUME exists". This contradicts the code and the new sentences in the same paragraph. Also "default 2, required": the source has no default, only the profile value 2 (wording). |
| N2 | docs (P3) | `tests/fixtures/r3_depth_inventory.json` (`decode_document` row) | The reason says "request, plan, prompt, progress … re-hashed against the sha256 in the job record". Progress is never parsed by `decode_document` (it lives in `record_json`). The request is bound by its row digest, and after parsing by `request_sha256`, not by a record-named digest. The bound classification itself (`BOUNDED`, `MAX_STORED_JSON_DEPTH`) is correct. |
| N3 | test gap | `generation_pipeline.py:1956-1964` (`_restore_prompt`) | Reviewer mutant RM2 (drop the `generator_prompt_sha256` cross-check) **survives** both full resume test files (101 passed). Defence in depth only: the prompt bytes are already bound by the artifact row digest and the record-named `resume_artifacts.prompt.sha256`. Add one test with a consistent but different prompt document. |
| N4 | 246(b) arithmetic, by decision | `claude_call_ledger.py:337-341`, `:496-520` | Per-job escalation spend in a crash loop is bounded by `max_calls_per_job × (max_resumes_per_job + 1)`: 9 with the profile value 2, and at most 303 at the parser bound 100. `test_generation_resume_claude.py:35-45` already shows 5 calls for one job after one resume. The day cap is never exceeded: the `day_spent` query (`:343-347`) has no exemption filter, author mutant M5 kills the opposite, and I read it. No attacker lever exists (a resume needs a process restart). PM decision: whether the bound 100 is acceptable. |
| N5 | unsupported path | `generation_pipeline.py:1395-1403` vs `_resume_open_jobs` | A second `start()` racing a `submit()` could claim a just-admitted `accepted` job before it is in `self._runs`, and end it `resume_request_unavailable`. Production calls `start()` once, before serving (`generation_jobs_api.py:347`), so this is not reachable in the supported deployment. |
| N6 | evidence-scope cost | `claude_call_ledger.py` | The closure has not grown: `claude_call_ledger` was already in all five top scopes (checked with the test's own `_closure`), and `generation_resume`, `generation_pipeline`, `generation_jobs` and `generation_pipeline_runtime` are in none. The ledger bytes changed, though, so the five top scope digests change and earlier qualification reports bound to them will not re-validate. Expected, not a defect; for the PM to note. |

## Residual judgements (brief asks)

- **Residual 1 (two live processes):** not blocking. The stale run's progress merge is fenced, and every candidate `add_artifact` is preceded by a fenced `_save_progress`, so a superseded run cannot add a candidate. A stale hosted run is mid-call at worst, and the new run never re-sends a hosted call, so there is no double charge. The worst case is a duplicate self-hosted GPU call, plus an exemption of a still-live Claude call that the day cap still counts. Outside the supported topology (one process per store, documented).
- **Residual 2 (unfenced terminal):** not blocking. In one process, `_resume_open_jobs` excludes `self._runs`, so no superseded run exists. Across processes, both terminals are verdicts over the same re-verified candidate set, and the first terminal wins in the store.
- **Residual 3 (hosted resume with fewer candidates):** verified capped, never a pass. Probe: `completed_unverified`, `reason_codes ['capped_n_incomplete']`, `passed False`. With zero kept candidates it ends `failed` with `cloud_dispatch_interrupted` or `cloud_resume_not_redispatched`.

## Coverage

| Dimension | Result | Evidence |
|---|---|---|
| Fail-closed stage allowlist | OK | `RESUMABLE_STATES` (`generation_jobs.py:121-130`); `claim_resume` refuses others; `_restore_run` re-checks (`:409`). `correcting` ends `correction_interrupted` under both policies (`:734`). There is no durable `concluding` state: `CORRECTING` is written before the corrector is called (`:2959-2975`). |
| Bindings: candidate bytes and digests | OK | Row re-hash, progress-digest compare (reviewer mutant RM1 killed), ordinal closure check (`:2006-2007`), torn last entry only. |
| Bindings: ledger, plan | OK | Record-named ordinal and digest, `ledger_sha256`, `original_prompt_sha256`, planner ids, `enhanced_prompt_id is None` (RB-04). |
| Bindings: bundle, references, retrieval snapshot | OK | `read_verified_bundle` (record digest, service bundle, blob set), per-reference re-hash, expiry → `resume_retrieval_expired`, leftovers in early stages → `resume_retrieval_partial`. |
| Bindings: configuration, profile digest | OK | `recover_interrupted` and `claim_resume` give `config_changed` (author mutant M3). |
| Bindings: model identity | OK | Recorded vs `limits.identity` (reviewer mutant RM3 killed); per-chunk server identity is still checked in `ingest`. |
| Bindings: request | OK | `parse_request` exact types, `_resolve` again, `request_sha256` and document equality. |
| No double charge: Gemini | OK; **evidence part FAIL (F1)** | Dispatch marker written before send. A hosted call is never re-sent at `generating`, and an `enhancing` entry is refused. |
| No double charge: Claude, 246(b) | OK | Exempts only `reserved` / `dispatch_started` rows, per job, idempotently. The day count is unfiltered. N4 gives the bound. |
| Concurrency: two restarts, restart plus cancel | OK in the supported topology | CAS claim (`job_version_stale`); cancel at claim, at hook time and after registration (no await gap, `:1782-1790`). |
| Leases and GPU residency | OK | No lease code changed; resumed runs enter through `_run` (`_slots`, `_heavy`). The hosted or no-call generation stage is `heavy=False`. |
| 253, GEN-CORRECT | OK | Store `_recover_one` and `aclose` path; correction never resumed; `_abandon_orphans` runs after resume. |
| VERIFY-ESC shared cap and window, 250b enhancement overrun cap | OK | Route persisted per job; `enhancement_timeout` survives through the stored prompt `cap_reasons` (test at `:272`). |
| Selection deadline during downtime, 246(c) | OK | `_restore_wait` `remaining = max(0, …)`; job deadline checked at claim. |
| Resume budget, 246(d) | OK | `resumes >= max` gives `max_resumes_exceeded`; 0 is valid. |
| Configuration audit and literals | OK | `max_resumes_per_job` is required, `StrictInt 0..100`, in five profiles, with override and refusal tests. Committed profiles stay `fail`. The literal classes in the task file are correct. |
| Default `fail` unchanged | OK | No resume evidence is stored. `resumes` is absent (fence 0 == 0). `heavy` is unchanged because `calls` is non-empty. |
| Profile digests and inventories | OK | The YAML delta is exactly one `max_resumes_per_job: 2` line in each of five files; only dev and linux-h200 are pinned. The reader-inventory row is the pipeline's own `_resolve` (submission → `ResolvedSubmission`), not an auto-reference producer: that inventory covers the correction-side `auto_reference_access` family, and generation reference bytes go through `read_verified_bundle` and `read_artifact`. Depth-inventory wording: N2. |
| Evidence scopes | OK | `test_evidence_hash_scopes.py` unchanged (empty `git diff --stat`); closure not grown (N6). |
| Secrets and paths | OK | No new path, credential or network code. New artifact kinds are purged with retention, and no API route serves them. |
| Tests and mutants | OK, plus N3 | Author M1-M10 sampled by reading. Reviewer mutants: RM1 (progress digest) killed; RM2 (prompt cross-check) survived (N3); RM3 (generator identity) killed. |
| Docs truthfulness | N1, N2 | The task-file claim that `configs/README.md` documents both keys is true, but a stale sentence remains. |

## Commands (copied tree; env `PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=<tree>/src`, `TEMP`/`TMP` under scratch; import origin asserted as the copied tree)

- Probe: `test_slot.py -- python -m pytest tests/unit/test_review_probes.py -q -s` gave `1 failed, 2 passed` (F1 reproduced; hosted cap and fail-policy control printed).
- RM1: `-k "rb_ or rt_ or keeps"` gave `1 failed` (killed). RM2: full `test_generation_resume_pipeline.py` + `test_generation_resume_documents.py` `-n 2` gave `101 passed` (survived). RM3: `-k rf_` gave `1 failed` (killed). Source restored (`cmp` identical).

## not_run

- The author's 1408-test delta batch, ruff, mypy, and the author mutants: unchanged bytes (decision 111).
- Hypothesis `explore` profile: no grammar change beyond `parse_progress`/`remaining_ranges`; the derandomized oracle was read.
- A real `taskkill` / `kill -9`; Windows/Ubuntu CI; GPU, live and cloud tests: out of scope or not authorized.

## Attempt 2 delta re-review (`b3bdf560..97fb2845`)

### Verdict

**PASS. No P0-P2.** F1 is fixed. One new **P3 regression in the changed lines** (A2-1, reproduced) has a one-line fix that I validated. Recommended: fix it at integration, then send it to one fresh reviewer (decision 111). The `test_rc_two_services` flake has a proven cause that the supported deployment cannot reach (A2-2).

### Per-finding status

| Finding | Status | Evidence |
|---|---|---|
| F1 (P2) | **Fixed** | Read: `_save_progress` (`generation_pipeline.py:1698-1705`) adds `cloud_generation` / `generator_errors` to every progress save. `_flush_record` (`:1707-1724`) runs on the resume stop (`:2188`), shielded and epoch-fenced. The lists are appended across attempts because the resumed `run.record` starts from `dict(job.record)` and `_register_cloud_record` appends to it. Scenarios: **hosted job**: `test_f1_a_hosted_job_stopped_and_resumed_keeps_both_call_records` (my a1 probe) and `..._a_finished_hosted_call_is_durable_before_any_stop` (hard-kill equivalent). **Double resume**: `..._a_second_resume_keeps_the_records_of_every_attempt`. **Claude escalation record**: the job record holds none (`planner` holds only provider and model; verification escalation is refused while the pipeline is enabled). The ledger rows and the exemption are untouched by this diff. **Correction link**: the flush is skipped while `run.job_id in self._concluding` (`:2182`), `correcting` is never resumed, and that path is unchanged. Superset sweep at four stop points. |
| N1, N2 | Fixed | `configs/README.md:368` and the `r3_depth_inventory.json` reason text are now accurate. |
| N3 | Fixed | `test_rm2_...` covers four fields (the author reports RM2 killed; I did not rerun it). |
| N4 | Applied | `le=10` (`config.py:6315`) and `MAX_RESUMES_BOUND = 10`, classed safety-bound. Tests: 10 accepted, 11 refused. **PM decision pending user review.** |
| N5, N6 | Notes, unchanged | Accepted as residuals. |

### Author's extras

- **`_runners` (wait_idle, aclose): correct, but no test pins it.**
  - **Mechanism.** `_run` pops `_tasks` in its `finally` (`:2168`) before `_flush_record` or `_finalize_incident`. `_runners` is discarded by a done-callback only once `_run` has returned (`:1277-1281`). `_start_runner` is the only `create_task(self._run…)` site, used by both submit and resume.
  - **No deadlock.** No runner awaits a `_concluding` event (only `cancel` and `aclose` do, at `:1470` and `:1268`), and the non-runner conclusions (manual select, timers) never await a runner.
  - **No hang.** The post-pop phase is local DB writes only (shielded release, the flush, the terminal write).
  - **No lost terminal.** `aclose` now waits for the post-pop write, and it does not cancel that runner, because the runner has already left `_tasks`.
  - **Cancel.** The cancel path is unchanged, but it is a sibling of the fixed race and was not fixed: `cancel()` (`:1464`, `:1473`) still looks up `_tasks`. A cancel arriving after the runner's `finally` sees no task, so it can return the pre-terminal state. This is pre-existing and P3: the reply is stale, the terminal is right.
  - **Mutant RM4 survived.** It reverts both `_runners` uses to `_tasks`, and `test_generation_resume_pipeline.py` still gave `66 passed`. Add one test that calls `wait_idle()` while a runner is inside its terminal write (for example, a store double whose terminal write is blocked).
- **`test_rc_two_services`: cause proven, and the supported deployment cannot reach it (A2-2).**
- **Re-derivation of `request` and `escalation_job_id`: nothing forged.**
  - The values come from `_restore_submission` (`:1834-1852`), which binds the stored request to the row's `request_sha256` (written at admission) and to document equality, after `claim_resume` has already refused a changed `config_sha256`. `record_document()` is the same method that `submit` uses (`:1412`).
  - `escalation_job_id` is `job.job_id`, identical to the value `submit` writes (`:1413`).
  - `setdefault` never replaces a stored value.
  - The author's mutant F1-request is killed, and the test asserts equality with the original values.

### New findings

| # | Sev | File:line | Exact input | Observed vs expected | Minimal fix | Proof | Bug class / sibling sweep |
|---|---|---|---|---|---|---|---|
| A2-1 | **P3** (no false pass; a PM may raise it to P2: wrong terminal state with a false cause) | `generation_pipeline.py:1716` (`_flush_record` writes `{**run.record, "caps_progress": sorted(run.caps)}`), read back at `:1893-1896` | Probe `test_review_a2_flush_probe.py`: attempt 1's enhancement returns the fallback prompt (`cap_reasons=("enhancement_timeout",)`, decision 250b). The service stops while `_store_prompt` runs, i.e. after `run.caps.update(prompt.cap_reasons)` (`:2269`) and before `_advance(GENERATING)` (`:2294`). A restart under `resume` then runs a normal enhancement. Control: the same run with the flush disabled (a1 behaviour). | **Observed (a2):** stopped `enhancing`, `caps_progress=['enhancement_timeout']`. Final state `completed_unverified` / `candidate_unverified`, `caps=['enhancement_timeout']`, although the resumed enhancement ran once with no fallback. **Control:** `completed` / `all_automated_checks_passed`. **Expected:** the cap of an abandoned enhancement does not cap the attempt that re-ran it; the result should be `completed`. The author's note "F1-capsflush ... unobservable" is therefore wrong. | Flush only the evidence keys: `update = {key: run.record[key] for key in (*_CALL_EVIDENCE_KEYS, "request", "escalation_job_id") if key in run.record}`. Validated on the copied tree: `test_generation_resume_pipeline.py` plus the probe gave `68 passed`, and the probe then gives `completed` in both arms. | reproduced | **Class:** evidence scoped to one stage attempt is promoted to durable job-scoped evidence and restored into a re-run of the same stage. **Sweep:** `caps_progress`: reproduced. `licence` (`:2285-2286`, set only when non-empty): reasoned. A stale attempt-1 licence survives when the re-run enhancement sends no references, so the record over-reports duties. `prompt` and `resume_artifacts.prompt`: overwritten unconditionally by the re-run; safe. `retrieval`: every write is in `_retrieve`, before the ENHANCING transition; safe. `planner` and `ledger_sha256`: overwritten by the re-plan; safe. `ranking` and `automatic_passes`: set just before `_conclude` or `_await_selection`; safe. |
| A2-2 | Residual (not reachable in the supported deployment) | `generation_pipeline.py:1771-1776` (the refusal terminal in `_resume_one` is not epoch-fenced; residual 2) | Probe `test_probe_two_services` ×120 (two services, one store, `gather(start(), start())`). Control: `test_probe_one_service` ×40 (one service per store). | **Two services:** 4/120 ended `failed` / `resume_candidate_tampered`. Every failure shows the same trace: `resumes=1`, the refusal came from one service, and the other service ran the resume (`runs=0+1`, `gen=0+1`, ordinals `[0,1,2(,3)]`). **Mechanism:** A claims (epoch 1); B claims again (epoch 2) and starts generating; A's `_restore_progress` checks its epoch-1 progress snapshot against the live listing (`:2046-2048`), sees B's new candidate ordinal and refuses; A's `_finalize` then writes FAILED with `{**claimed.record}` over B's live run. That moves `resumes` back from 2 to 1 and blames tampering when nothing was tampered. **One service:** 40/40 `completed`. In one process the claims are sequential (`_resume_open_jobs`, with `tried` and `_runs` excluded) and `start()` runs once before serving, so no second claimant exists. | Optional hardening: before the refusal `_finalize`, re-read the job and write only if `_resumes_of(job.record) == epoch`, or give the terminal write an `expected_resumes` fence. Keep the test's relaxed assertion; it matches the proven cause. | reproduced | **Class:** an unfenced terminal write by a superseded epoch (residual 2). **Sweep:** `_finalize_incident` from a superseded runner is unreachable: a superseded runner raises `_SupersededError` and returns before any write. The terminal refusals in `claim_resume` happen under the CAS. |

### Commands

All runs used the copied tree `.tmp/r3-gen-resume-a2-review/tree` (`src tests prompts configs contracts scripts`, plus `pyproject.toml`; no reparse points). Environment: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` set to the tree, `TEMP`/`TMP` under the scratch tree. The import origin was asserted as the copied `src`. Every run went through `test_slot.py` with `-n 2` at most.

- Probes: `test_review_a2_probes.py` gave `80 passed` (two services ×40, one service ×40), then `80 passed` (two services ×80, instrumented). The outcome counts are taken from the probe log; the test results do not show them. `test_review_a2_flush_probe.py` gave `2 passed`, with the outcomes in its log as quoted above.
- RM4 (revert `_runners`): `test_generation_resume_pipeline.py` gave `66 passed` (**survived**).
- Proposed A2-1 fix (not a mutant): `test_generation_resume_pipeline.py` plus the flush probe gave `68 passed`. The source was restored, and its hash equals the worktree file's.
- Kept: probe sources and logs under `.tmp/r3-gen-resume-a2-review-probes/`. The rest of the scratch area was removed.

### not_run (attempt 2)

- The author's tests on the committed bytes as a separate run: not repeated (decision 111). The 66 tests did pass inside the RM4 and fix-check runs, but those ran on modified source.
- ruff and mypy: no suspicion.
- Reviewer mutants 2 and 3: not needed. RM4 was the riskiest uncovered change, and the A2-1 fix check covers the flush.
- The two failures outside this diff, `test_r3_gen_enhance_deadline::...timing_sink` and `test_r3_sqlite_generation_json::...model_parser`: not run. The delta touches neither `editor_process.py` nor the enhancement deadline code.
- Full suite, CI, the Hypothesis `explore` profile, a real hard kill, GPU, live and cloud tests: out of scope.
