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
