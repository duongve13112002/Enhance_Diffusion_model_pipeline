> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 GEN-PIPELINE, attempt 1

Developer (Sonnet 5.5, effort high), 2026-10-10, branch `r3-gen-pipeline-20261010`. Risk: high (architecture, lifecycle, evidence binding). Q-4 (2026-10-09): keywords, then knowledge top-k keywords and top-m references each, optional VLM enhancement, generate with the references (text-only generate when none). Correction (GEN-CORRECT) is out of scope and has no stub.

## Task brief (summary)

- **Objective:** `generation_pipeline.py` (orchestrator), `generation_jobs.py` (durable store), `generation_jobs_api.py` (routes), `generation-run` CLI, service wiring in `correction_production.py`, residuals GEN-CONFIG C-01/C-02/N-02, GEN-RETRIEVAL N2, GEN-SELECT-ACCEPT wiring, CLAUDE-ESCALATION (one `escalation_job_id`).
- **Current status:** implemented and locally verified except the items under `not_run`. Not committed (`git add` only).
- **Fail-closed invariant:** one function (`_terminal_for_verdict`) names `completed`; the closed terminal set is an allowlist; the store refuses `completed` without a pass proof; verdict caps must equal job caps; an unknown error ends `failed`.

### Research required before code

Answered from the repo code at the installed versions and by probes (see the evidence table). No network or live model was used.

### Configuration impact

`generation_pipeline.enabled`, `deadlines.*`, `store.*`, `admission.*` (new `max_concurrent_heavy_stages`), `acceptance.max_identity_references_per_call` and `max_identity_extra_calls`; sources `src/image_correction/config.py`, profiles `configs/dev.yaml`, `linux-h200.yaml`, `qwen-image-2-1.example.yaml`, `external-sglang-qwen-image-2-1.example.yaml`, `evaluation/r3-gen-8gb.example.yaml`; test factories `tests/config_factories.py`.

## Completion report

- **Work completed:** see the file list below. 351 new tests plus fixes to 4 existing test files.
- **Result and evidence:** delta run `2970 passed, 1 skipped` (`-n 2`, slot limiter, 224 s); ruff and mypy clean; 12 mutants, 12 killed (M2 after one strengthening).
- **Important changes and reasons:** the pass decision is a pure function of checked facts (property-tested); an interrupted job is a terminal non-pass (PM-2); selection wait sits outside the job deadline and holds no lease (PM-3).
- **Problems, risks and remaining work:** residuals and PM decisions below.

Files (new): `generation_pipeline.py`, `generation_pipeline_runtime.py`, `generation_jobs.py`, `generation_jobs_api.py`, `generation_run.py`; tests `test_generation_pipeline{,_failures,_runtime,_properties,_config,_wiring}.py`, `test_generation_jobs{,_api}.py`, `test_generation_run.py`, `generation_pipeline_doubles.py`. Changed: `config.py`, `cli.py`, `correction_production.py`, `correction_jobs_api.py` (public `correction_request_authorizer`), `image_generation_client.py` (`with_enhancer`), `reference_generation.py` (`from_resolved`), `generation_references.py` and `knowledge_auto_bundles.py` (licence fields, PM-1), the five profiles, `configs/README.md` (C-02 and the new settings), `tests/config_factories.py`, `test_auto_reference_off_golden.py` (two digests), `test_correction_production.py` (fixtures gained `generation_pipeline=None`), `test_generation_registry.py` (C-01), `auto_reference_doubles.py`, `generation_retrieval_doubles.py`.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Acceptance, selection and retrieval APIs and their trust rules | `generation_acceptance.py`, `generation_retrieval.py`, `generation_references.py` at the branch base | raw | `accept_generation_candidates` is async, trusts only `judge_candidate`, needs the original trusted ledger, caps make a clean candidate `completed_unverified`; `retrieve_generation_references` is blocking (run in a thread) | source-verified |
| Enhancer, generator client and `plan_generation_calls` signatures and errors | `prompt_enhancement.py`, `image_generation_client.py`, `reference_generation.py`, `generation_registry.py` | raw | `GenerationError(code, status)`, `overloaded` is 429; the client's embedded enhancer must not run in the pipeline (`with_enhancer=False`) | source-verified |
| Stage vs job deadline distinction | Python 3.12 `asyncio.timeout` / `Timeout.expired()` on the installed interpreter | experiment | `expired()` is true only when this scope's timeout fired; an inner timeout raises `TimeoutError` with `expired()` false (tests DL-01, DL-04) | experiment |
| Cancelling an await without abandoning a thread | `asyncio.shield` + `asyncio.to_thread` | experiment | the thread keeps running; awaiting it after our own `CancelledError` keeps the client bound honoured; a thread exception is not a cancel (RT-05 regression found and fixed) | experiment |
| SQLite guards | store triggers, raw `sqlite3` connection with `isolation_level=None` | experiment | `RAISE(ABORT)` triggers refuse state outside the allowlist, edits of a terminal row and deletes even from a raw connection | experiment |
| FastAPI mounting | FastAPI 0.141.1: `include_router`, `app.router.lifespan_context` | experiment | included routers are wrapped (`_IncludedRouter`), so routes are verified over HTTP, not by walking `app.routes`; reassigning `lifespan_context` chains startup and shutdown | experiment |
| HTTP test transport | httpx `ASGITransport` | experiment | does not run the lifespan (tested through `lifespan_context` directly); a non-ASCII header value cannot be sent | experiment |
| Strict request types | pydantic v2 `StrictInt`, `StrictStr`, `StrictBool`, `StrictFloat` | experiment | bool and float are refused for ints; `StrictFloat` accepts an int in python mode (existing config behaviour, not changed) | experiment |
| UTF-8 prompt file | CPython `bytes.decode("utf-8")` | experiment | a UTF-16 or lone-surrogate encoding fails strictly; a UTF-8 BOM decodes, so it is refused explicitly | experiment |
| Token budget of the generator prompt | no tokenizer available offline | none | `Utf8UpperBoundBudget` counts UTF-8 bytes as a conservative upper bound; that special tokens add nothing is an **assumption** | assumption |

### Configuration audit

| Value | Configuration path | Validation | Profile | Override or failure test | Class |
|---|---|---|---|---|---|
| pipeline switch | `generation_pipeline.enabled` | bool; enabled needs planner, qwen verifier, default generator | all five: `false` | `test_generation_pipeline_config` (enabling, profiles), API 503, `test_pipeline_disabled_refuses_before_any_stage` | configurable |
| job and stage deadlines | `deadlines.{job,planning,retrieval,enhancement,generation,verification}_seconds` | StrictInt 1..86400, stages sum within job | dev, h200, examples | override and refusal parametrized per field; DL-01..04 | configurable |
| store paths | `store.database_path`, `store.artifact_root` | contained in `data/` and `runs/`, distinct, links resolved | all five | outside-path refusals; wiring test non-default paths | configurable |
| store limits | `store.busy_timeout_ms`, `idempotency_ttl_seconds`, `retention_seconds`, `max_recovery_jobs` | ranges (retention 0 allowed) | all five | per-field override and refusal; wiring reads them; TTL and retention behaviour tests | configurable |
| admission | `admission.max_concurrent_jobs`, `max_queue_jobs`, `generator_busy_retries`, `generator_busy_backoff_seconds` | ranges | all five | overrides, refusals, 429 test, CL-05 | configurable |
| heavy-stage slots | `admission.max_concurrent_heavy_stages` (new) | StrictInt 1..64 | 1 on dev and 8 GB example, 4 elsewhere | override, refusal, CL-01/02 peak counter | configurable |
| identity-judge caps | `acceptance.max_identity_references_per_call`, `max_identity_extra_calls` (new) | 1..64 and 0..8 | 4 and 1 | override, refusal, passed into acceptance | configurable |
| selection mode and wait | `acceptance.selection`, `selection_deadline_seconds` (existing) | enum, 1..604800 | automatic, 3600 | DL-14, manual-selection tests, CLI refuses manual | configurable |
| prompt length bound | `_MAX_PROMPT_CHARACTERS = 1_048_576` | parser bound | n/a | UN-02 (blank, NUL, surrogate) | protocol-bound |
| prompt file bound | `MAX_PROMPT_FILE_BYTES = 1_048_576` | parser bound | n/a | `prompt_file_too_large` test | protocol-bound |
| artifact kinds, media types, size caps | `ARTIFACT_KINDS`, `_MEDIA_TYPES`, `MAX_ARTIFACT_BYTES`, `MAX_RECORD_BYTES` | store contract | n/a | invalid-argument tests | protocol-bound |
| job id and key formats | `gen-` + 24 hex; `^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$` | identifiers | n/a | UN-04, path-traversal tests | protocol-bound |
| cap codes | `deadline_exceeded`, `n_incomplete`, `retrieval_unavailable`, `reference_not_assignable` | strings in evidence | n/a | cap tests | protocol-bound |
| candidate route index width (4 digits) | `generation_jobs_api.py` | parser bound | n/a | candidate route test | safety-bound |
| CLI actor `cli-operator` | `generation_run.py` | single local operator label | n/a | run tests | protocol-bound |
| byte-count token budget | `Utf8UpperBoundBudget` | conservative bound (assumption above) | n/a | runtime tests | safety-bound |
| scripted fixtures | tests only | n/a | n/a | n/a | test-only |

No literal is classified `defect`. No hidden default of a material deployment value was added.

## Tests

| Area | File (tests) | Pins |
|---|---|---|
| Orchestrator | `test_generation_pipeline.py` (17), `..._failures.py` (50) | single `completed` writer (AST), terminal allowlist, FT-01/03/04/06/10-12/15-18/21, RT-01/02/04-06, ID-01-04/06/09-11, LC-01-03/Q-2, DL-01-04/08/09/11/12/14, CL-01/02/04-06/12, UN-01/02, manual selection |
| Production stages | `..._runtime.py` (29) | ES-01 (job id as escalation id), FT-10/12 roster, FT-26/27 planner mapping, CL-07-09/15, routing, family and style |
| Property | `..._properties.py` (17) | `completed` iff every proof holds (oracle independent), single-proof removal, no-verdict runs never complete |
| Store | `test_generation_jobs.py` (39) | IR-01-05/07-09, ID-05/07, PP-01-03, UN-04, N2, pass-proof guard, DB triggers, retention |
| API | `test_generation_jobs_api.py` (34) | closed body, 4xx/5xx codes, ownership, 429, cancel, select, candidate route, timeout-owned submit, lifespan |
| CLI | `test_generation_run.py` (15) | UN-01/03, exit codes, no-overwrite, confirm-live |
| Config | `test_generation_pipeline_config.py` (144) | CF-01/02/03/06/07, DL-05 |
| Wiring | `test_generation_pipeline_wiring.py` (6) | store limits from profile, disabled is inert, enabled mounts routes |
| Residuals | `test_generation_registry.py` (C-01), `test_auto_reference_off_golden.py` | C-01 external-first, new golden digests |

Pre-mortem rows **not pinned** and why: FT-02, FT-05, FT-07-09, FT-13/14 (retrieval allocation, owned and tested by GEN-RETRIEVAL; the pipeline only records the bundle caps); FT-22 and FT-23 (no Gemini kind in generation, no correction mode, GEN-CORRECT); FT-25 (reference pixel budget: not tested here); FT-28 (correction dispatcher not involved); CL-03 (no stage grouping, no model reload counter); CL-10 (the lease belongs to the stage implementations; an unmapped stage error ends `failed: internal_error`, not pinned with a stranded-lease double); CL-11 (the single-claim guarantee is thread-based, no subprocess test); CL-13 (only separate jobs' chunks are not merged by construction); CL-17 (DINO client owned by GEN-SELECT-ACCEPT); RT-08 (the service clock is timezone-aware UTC); LC-04 (superseded: duties come from the frozen bundle, no registry re-read), LC-05 (one reference set per job, so per-candidate duties do not exist), LC-06 (rights actions untouched); ES-02-ES-06 (generation verification has no Claude escalation, see residuals); IR-02 only for a changed `n`, IR-05 only for plain and `awaiting_selection` states; IR-06 (no crash-injection test; write order is file then row by code); PP-04 and PP-05 (Windows plus Ubuntu by dispatch, long Windows paths), PP-06 only as "writes nothing outside its root"; UN-05 only through FT-10; DL-06/DL-10 (service-level race) partial.

## Mutants (copied allowlist tree `src tests prompts configs contracts scripts tasks`, focused tests, `-n 2`)

| Mutant | Result |
|---|---|
| M1 pass allowed with a cap | killed |
| M2 selection status unchecked | **survived first**, then killed after adding the one-proof-removed tests |
| M3 deadline with zero candidates `>=` | killed |
| M4 any thread exception sets the cancel flag | killed |
| M5 enhancer-only duty always recorded | killed |
| M6 store accepts `completed` without proof | killed |
| M7 idempotency TTL boundary `<=` | killed |
| M8 queue capacity off by one | killed |
| M9 evidence loop returns at an external generator (C-01) | killed |
| M10 recorded bundle digest unchecked | killed (after adding the unrecorded-bundle test) |
| M11 unmeasured composed prompt trusted | killed (after adding the `None` case) |
| M12 stage deadline instant `<` | killed |

## Checks run

- `ruff format --check` over the 29 changed Python files: `29 files already formatted`. `ruff check`: `All checks passed!`.
- `mypy` (project config, `src/image_correction`) over the 13 changed source files: `Success: no issues found in 13 source files`. Tests are not part of the project mypy scope.
- Delta pytest, slot limiter, `-n 2`: 2970 passed, 1 skipped (symlinks unavailable on this host).
- Defect found and fixed by the new tests: `read_verified_bundle` (GEN-RETRIEVAL N2) read the recorded digest at `record["bundle_sha256"]` while the pipeline stores it at `record["retrieval"]["bundle_sha256"]`, so the recorded-digest binding never held. Fixed in `generation_jobs.py`.

## not_run

- `build_production_stages` and `generation_service_from_runtime` against real collaborators (needs services, credentials, GPU): only the store wiring and mounting are tested with `ScriptedStages` doubles. Live generation, VLM, DINO and Claude: not run (no network, GPU or credentials allowed).
- Windows plus Ubuntu CI dispatch: not run (this host is Windows; Ubuntu not available). PP-04/05 not run.
- Full suite: not run in the worktree (policy). `test_auto_reference_authority` and `test_auto_reference_use_guard`: not run (known hang).
- Mutants beyond the 12 listed: not run.

## PM decisions pending user review

1. **Enhanced-only reference (changed from "drop all"):** a reference found only through the caller-enhanced keyword plan is still sent but excluded from acceptance items; the job is capped `reference_not_assignable` and cannot pass.
2. **Structured-tags prompts fail closed** with `planner_identity_missing`: the structured shortcut records no model attempt, so no planner identity exists for acceptance.
3. **Byte-count prompt budget** is an assumption (above); a real tokenizer binding is a follow-up.
4. **Restart in `awaiting_selection` ends `needs_review`** (verdicts are untrustworthy after a restart; PM-2).
5. New settings `max_concurrent_heavy_stages`, `max_identity_references_per_call`, `max_identity_extra_calls` (defaults 1 or 4, 4, 1).
6. **Retention purge runs at service events** (start, submit, finalize), not on a timer.
7. PM-1 hash scope: licence and attribution duty fields were added to `AutoBundleRights` and `GenerationReferenceRecord`, which changes the generation bundle digests only (no run recorded them yet); profile pins for `dev.yaml` and `linux-h200.yaml` changed (new settings) and were recomputed.
8. `test_r3_gen_8gb_profile`: the 8 GB example lacked the `claude.escalation` block; added (pre-existing break).

## Residuals

- No Claude escalation in generation verification (CLAUDE-ESCALATION covers planner and enhancer through `escalation_job_id`; the shared cap is enforced there).
- Generation routes mount only with a `correction` block (same listener and authorizer); a generation-only host is not provided.
- `generation-run` writes candidate files after the run; with `retention_seconds: 0` the bytes may already be purged and `candidate_files` is empty (assumption, not tested).
- A timed-out submit returns 408 but the job is still created (owned task); the same key replays it.
- Hypothesis property uses a stand-in verdict object; real verdicts are covered end to end.

## Handoff

- **Current status:** attempt 1 complete locally and staged with `git add`; no commit. Ruff, mypy and the delta suite are green.
- **What was already done:** orchestrator, store, routes, CLI, wiring, config and profiles, residual fixes C-01, C-02, N-02, N2, golden digests, the tests and mutants above.
- **What the next agent must do:** review the first-pass dimensions with a reviewer that did not write this (two reviewers, high risk); triage the PM decisions above; recompute golden digests after any further config change; schedule the live 8 GB run and the Windows plus Ubuntu CI dispatch; bind a real tokenizer for the generator prompt budget.
- **What must not be repeated:** do not re-run `test_auto_reference_authority` / `test_auto_reference_use_guard`; do not add a second writer of `completed`; do not use the generation client's embedded enhancer; do not walk `app.routes` to enumerate FastAPI 0.141 routes; do not open a file for writing before its new content is built (a failed encode truncated a test file once; it was rebuilt and re-verified).

---

# R3 GEN-PIPELINE, attempt 2

Developer (Sonnet 5.5, effort high), 2026-10-10, same worktree (head = a1 `f55961f` plus the review commit `a18373b`). Risk: high. Scope: the whole first-review list in one attempt, as classes with sibling sweeps (decision 130). Not committed (`git add` only). Docs: this section and `configs/README.md`; the PM updates the index, notes and lessons at acceptance.

## Fix table

| Finding | Class and root cause | Fix | Pinned by |
|---|---|---|---|
| F1 stage time vs job deadline | One `TimeoutError` meant "deadline" for every stage. | `_stage` has two scopes: outer = job deadline (also covers the heavy-slot wait), inner = stage seconds (starts after the slot is acquired). Inner expiry (or a client's own `TimeoutError`) is `_StageOverrunError`, outer expiry is `_DeadlineExceededError` (`timed_out`). Rules: planning overrun = `failed planning_timeout`; retrieval overrun = text-only generation, cap `retrieval_unavailable`, record cause `stage_timeout` (R-229); enhancement overrun = plain prompt, no references, cap `enhancement_timeout`; generation overrun = that call's seeds fail, finished candidates are kept and verified, cap `n_incomplete` (none left: `failed generation_timeout`); verification overrun = `completed_unverified` / `verification_timeout`, never a pass. The blocking retrieval thread has a per-call stop flag, so an overrun never reads as a job cancel in a later stage. | `test_generation_pipeline_attempt2.py` F1 block (7), `test_generation_pipeline_failures.py` DL-01/03, planning, CL-06 |
| F2 unbounded caller fields; a record cannot strand a job | Prompt text was stored in the record and unbounded; a terminal write that failed left the job open and holding a queue slot. | `admission.max_prompt_characters` (413 `prompt_too_long` / `enhanced_prompt_too_long`, counted in characters, before a job exists); the record keeps SHA-256 digests and counts only. `_finalize` tries the full record, a minimal record (replacing the stored one), then the smallest record; a pass is never kept as a pass (demoted to `failed persist_failed`); a job nothing could be written for is `_stranded`, excluded from the queue count and retried by later submits and lookups. Recovery retries with `replace_record` on `record_too_large`. The API degrades an oversized receipt record to `{"record_omitted": "response_limit"}`. | attempt2 F2 block (5), `test_generation_jobs.py` (recovery at the bound, `replace_record`), API tests (2) |
| F3 interruption policy (decision 245) | A restart ended every open job, including a selection wait. | `store.interruption_policy` = `fail` (default) or `resume`; `resume` is refused at load and in the store with `resume_unsupported_until_gen_resume` (names GEN-RESUME). Running job: `failed` / `interrupted`. `awaiting_selection` jobs are restored: the selection deadline is re-armed from the wall clock; a choice or the deadline ends `needs_review` / `restored_after_restart` after re-hashing the stored candidate (`failed restored_candidate_unavailable` if it differs); a config change gives `needs_review config_changed`; an unreadable ranking gives `selection_state_unreadable`. `aclose` leaves waits open for the next start. A restored wait can never end `completed`. | attempt2 F3 block (9), jobs and config tests |
| F4 Claude escalation for generation verification | `verification_merge` works on the edit `VerificationPayload` (R-240); generation verdicts are `GenerationVerificationProvenance` with `verifier_provider_id: Literal["qwen"]` and the acceptance trust boundary (verdicts are produced only inside `generation_acceptance`). No Claude verifier path or disagreement record exists there; building one is a new high-risk acceptance change, not wiring. | **Refused at load**: an enabled `generation_pipeline` with `claude.escalation` allowing `verification` raises `generation_verification_escalation_unsupported`. Planner and enhancer escalation (shared 3-call cap, `escalation_job_id` = job id) still work. Never silently ignored. | config tests (5) |
| F5 bundle contract | Licence fields changed the wire shape under the same version. | `auto_reference_bundle_v3` (producer constant and Literal). `_parse_bundle` checks the version before schema validation: another string version gives `bundle_contract_version_unsupported` (precise, actionable); a missing or non-string version gives `bundle_invalid`. Both consumers (correction and generation) read bundles through that client. | `test_auto_reference_client.py` (+4 tests, 13 cases), golden digests |
| P3 404 for foreign jobs | Correction answers 403. | Kept 404 in generation (PM decision); comment at `get`. The 403 in correction is a separate residual. | existing foreign-job tests |
| P3 pre-mortem rows | CL-16, ID-12, PP-07 | CL-16 pinned at config (an unconfigured generator family is refused at load); ID-12 and PP-07 pinned by tests. | attempt2 P3 block |
| P3 surviving mutants | original-keyword filter in `reference_items`; bundle ledger check in `_retrieve` | Killer tests (M10, M11 below). | attempt2 |
| P3 `retention_seconds: 0` | Candidates purged before the caller can read them. | Refused: `retention_seconds >= 1` (config and store). | config and store tests |

Sibling sweeps: F1 covered all five stages, the client `TimeoutError`, the heavy-slot wait, the thread stop flag and the `run.cancel` leak; F2 covered every job-record write (`_advance`, `_finalize`, `_conclude`, `aclose`, `cancel`, recovery, API receipts) and every caller field (prompt, enhanced prompt, seed, n, key); F3 covered restart, graceful shutdown, config change, missing candidate, foreign actor, late choice and double choice.

## Configuration audit delta

| Value | Configuration path | Validation | Profile | Override or failure test | Class |
|---|---|---|---|---|---|
| interruption policy | `generation_pipeline.store.interruption_policy` | `fail` or `resume`; `resume` refused (names GEN-RESUME) | all five: `fail` | override and refusal tests, store test | configurable |
| prompt length bound | `generation_pipeline.admission.max_prompt_characters` (replaces the a1 literal `_MAX_PROMPT_CHARACTERS = 1_048_576`) | StrictInt 1..65536 | all five: 8192 | override, refusals, 413 service and API tests, digest-change row | configurable |
| retention floor | `store.retention_seconds` | `ge=1` (was 0) | unchanged | refusal of 0 | configurable |
| the `65_536` upper bound | `config.py` | prompt envelope limit | n/a | refusal above | protocol-bound |
| `_MINIMAL_RECORD_ITEMS = 32` | `generation_pipeline.py` | cap on caps kept in a fallback record | n/a | fallback tests | safety-bound |
| `PERSIST_FAILED`, caps `enhancement_timeout` and `verification_timeout` | `generation_pipeline.py` | evidence strings | n/a | F1/F2 tests | protocol-bound |
| `BUNDLE_CONTRACT_VERSION_UNSUPPORTED`, `auto_reference_bundle_v3` | client, producer | wire constants | n/a | F5 tests | protocol-bound |
| `GENERATION_RESUME_UNSUPPORTED`, `GENERATION_VERIFICATION_ESCALATION_UNSUPPORTED` | `config.py` | refusal messages | n/a | refusal tests | protocol-bound |

No literal is classified `defect`. Golden profile digests changed (new keys): dev `78c48b2f...` to `421dfb64acb08e3efef0ab5e2f9ac7fa19d15dc326dc0d6edc8c7eb7b2cf59ea`; h200 `38f8748d...` to `69bd407ff1fd12afc21762849be7d7535307476c28de0cbaa4693afb53dd30e9`.

## F5 evidence and requalification impact

- The wire bundle is v3 for **both** correction and generation (one shared schema). The attempt-1 statement that PM-1 "changes the generation bundle digests only" was inaccurate: the licence fields are in the shared `AutoBundleRights`, so the correction pairing is affected too.
- Stored or served v2 bundles no longer parse; they fail with `bundle_contract_version_unsupported`. A v2 client reading a v3 bundle fails by its own schema (`extra="forbid"`), outside this repository.
- Requalification needed: the knowledge service and the correction client must be deployed together at v3 before any live run. No code in this repository records v2 bundles, but any earlier live evidence that names the v2 bundle is evidence for the older build only.

## Mutants (copied allowlist tree, focused tests, `-n 2`)

| Mutant (changed line) | Result |
|---|---|
| M1 job-deadline expiry raised as a stage overrun (`_stage`) | killed |
| M1' `if job_scope.expired()` forced true | **equivalent**: a foreign `TimeoutError` is converted by `_within_stage`, so only the outer scope reaches that handler; kept as defence in depth |
| M2 retrieval overrun not capped `retrieval_unavailable` | killed |
| M3 a pass never demoted by the terminal fallback | killed |
| M4 prompt bound off by one (`>=`) | killed |
| M5 restored wait still open at exactly its deadline | killed |
| M6 restored candidate digest unchecked | **survived first**, killed after adding the ranked-digest mismatch test |
| M7 bundle contract version unchecked | killed |
| M8 retention floor 0 | killed |
| M9 stranded jobs counted against the queue | killed |
| M10 bundle `ledger_sha256` binding dropped (a1 survivor) | killed |
| M11 original-keyword filter in `reference_items` removed (a1 survivor) | killed |
| M12 `recover_interrupted` policy gate removed | **equivalent**: `GenerationStoreLimits` refuses `resume` at construction, so the second gate is redundant defence |

A first M5 variant (waiting jobs included in the recovery query) loops forever in `recover_interrupted`'s paging loop; it was dropped as unusable, and the harness now kills the process tree on a timeout.

## Checks run

| Check | Result |
|---|---|
| `ruff format --check` over the 17 changed Python files | `17 files already formatted` |
| `ruff check` (same files) | `All checks passed!` |
| `mypy` (project config, `src/image_correction`) | `Success: no issues found in 245 source files` (run before the three formatting-only rewrites) |
| Delta pytest (jobs, jobs_api, pipeline, failures, attempt2, config, runtime, wiring, properties, run, golden, auto_reference_client, retrieval, registry, correction_production, r3_gen_8gb_profile, test_config), slot limiter, `-n 2` | `880 passed in 57.66s` |
| Wider config-loading group (23 files incl. knowledge bundle service, claude config/escalation, CLI, profiles), before the last test added | `1354 passed, 1 skipped, 1 failed`: the failure is the pre-existing `test_automatic_config` residual below |
| New tests | `test_generation_pipeline_attempt2.py` 29, client +4 functions (13 cases), API +2, jobs +4, config +9, failures rewritten DL tests |

Line endings: the first LF-vs-CRLF run showed a whole-file `ruff format` diff on 13 files (text-mode rewrites on Windows produced CRLF); all changed files were normalized to LF before the checks above.

## not_run

- Live generation, VLM, DINO, Claude and any service (no network, GPU or credentials allowed); doubles only, labelled.
- Windows plus Ubuntu CI dispatch. Full suite (worktree policy). `test_auto_reference_authority` and `test_auto_reference_use_guard`.
- Mutants beyond those listed.

## PM decisions pending user review

1. **Generation overrun:** a call that uses up the generation stage fails only that call's seeds; finished candidates are verified and the job is capped `n_incomplete`.
2. **Enhancement overrun:** falls back to the plain prompt without references (text-only), capped `enhancement_timeout`.
3. **Restored waits end `needs_review`**, never `completed` (verdicts do not survive a restart); `aclose` leaves waits open for the next start.
4. **Retention floor 1** (0 refused instead of defining a read window).
5. **Prompt text is no longer stored in the job record** (digest and counts only).
6. **F4 refused at load** instead of wired (reason above); wiring is a separate task if wanted.
7. **`fail` policy keeps `timed_out`** for a running job whose deadline already passed at restart; other running jobs end `failed interrupted`.
8. Key name `interruption_policy` and the 8192 profile default for `max_prompt_characters`.

## Residuals

- `generation-run` (CLI) calls `service.start()`; against a database shared with a live server it would recover that server's running jobs (pre-existing design).
- Correction answers 403 for foreign jobs, generation 404.
- `tests/unit/test_automatic_config.py::test_every_committed_profile_declaring_automatic_names_both_keys` fails at the base head: `configs/evaluation/r3-gen-8gb.example.yaml` (added by a1) declares `review.mode: automatic` but is not in `AUTOMATIC_PROFILES`. Not touched here (needs a PM choice: list it, or change the profile).
- Restoring a wait needs the same `config_sha256`; any config change ends waits as `needs_review`.

## Handoff

- **Current status:** attempt 2 complete locally, staged with `git add`, no commit.
- **What was already done:** F1-F5 and the P3 list above, tests, mutants, golden digests, `configs/README.md`.
- **What the next agent must do:** review the delta only (each finding fixed, no regression in the changed lines); triage the PM decisions; decide the `test_automatic_config` residual; align the knowledge-service and correction deployments at bundle v3.
- **What must not be repeated:** do not run `test_auto_reference_authority` / `use_guard`; do not name `GenerationJobState.COMPLETED` outside `_terminal_for_verdict`; do not give a restored wait a pass; write source files with LF endings (a text-mode rewrite on Windows produced CRLF and a whole-file `ruff format` diff once).

---

# R3 GEN-PIPELINE, attempt 3

Developer (Sonnet 5.5, effort high), 2026-10-10, same worktree (head `703faeb`). Risk: high. Scope: A2-1 and the three P3 test gaps of `tasks/R3_GEN_PIPELINE_A2_REVIEW_CLAUDE.md`, user decision 247 item 8 and R-244, PM decision 7, the `test_automatic_config` residual. Not in scope: Claude verification escalation for generation (R-243; still refused at load). Not committed (`git add` only).

## Fix table

| Finding | Class and root cause | Fix | Pinned by |
|---|---|---|---|
| A2-1 (P2) | An in-memory owner (a restored wait and its timer) was removed before a fallible read, and only `GenerationJobStoreError` was caught. | `_select_restored` re-checks first (`_recheck_restored`, no state change) and removes the wait only afterwards. An unexpected error leaves the wait registered and its timer armed and answers a retryable 503 `restored_recheck_unavailable`; the deadline still applies. The timer path keeps its rule (pop, then any error ends the job `failed internal_error`). | attempt3: transient `OperationalError` and `PermissionError` (the retry then succeeds), persistent error (503 twice, then `failed internal_error` at the deadline, slot freed) |
| Decision 247 item 8 | A deserialized verdict is not evidence of a pass (acceptance trust boundary), so a restored wait could only review. | At `awaiting_selection` the ranked verdicts are stored as artifact `verdicts` (`generation_verdict_record_v1`, canonical JSON), its digest in the job record (`verdict_record_sha256`), plus `planner` and `references_sha256` in the record. A choice or the deadline re-hashes the candidate bytes, the verdict record (artifact row digest and job-record digest) and its bindings: job id, request digest and `config_sha256` (job head and service), planner ids, ledger, prompt and references digests, stored rank order, candidate digest, caps, counts and the pass allowlist. Then `_terminal_for_verdict` decides over a `_RestoredVerdict` (still the only function that names `completed`). A decision `failed` (binding mismatch) becomes `needs_review`. | attempt3: 19 tamper cases (consistent rewrites), digest/missing/changed-bytes/older-build cases, head config change, deadline path; properties: no single-field change forges a verdict |
| R-244 (decision 247) | A tag-style prompt took the code-owned structured parser, so its ledger had no planner attempt and `planner_identity_missing` failed the job. | The planner contract refuses an invocation with no untyped segment ("the planner requires at least one untyped prompt segment"), so the shortcut cannot simply be sent to the VLM. Every generation prompt is now declared natural language (`generation_planning.generation_prompt_envelope`, used by planning, keyword building, caller-enhanced keywords and admission), so the VLM classifies all text. Envelope id and digest are unchanged. Correction keeps its parser. `planner_identity_missing` stays for a ledger with no successful attempt. | planner tests (3 raw forms, envelope identity), runtime test with a real planner service |
| A2-2, A2-3, A2-4 (P3) | Test gaps from mutants. | Asserts added: the demoted pass has `result.passed` not true; the stop flag really stops the client (and the test ends well inside the client bound); `failed_seeds` of a partly stored overrunning call lists only unstored seeds. | attempt2 (2 asserts), attempt3 (1 test) |
| `test_automatic_config` residual | `r3-gen-8gb.example.yaml` is an automatic profile. | Added to `AUTOMATIC_PROFILES`. | `test_automatic_config.py`: 26 passed |
| PM decision 5 | `timed_out` for a running job past its deadline at restart. | Kept (`recover_interrupted`); documented in `configs/README.md` and below. | existing jobs tests |

## Invariants

- **No owner is dropped before fallible I/O.** Every path that removes a wait either concludes the job durably (`_finalize` never raises: it tries three records, then marks the job stranded and reaps it) or leaves the wait registered and selectable.
- **A restored wait is never a pass by itself.** `completed` needs, at once, candidate bytes equal to the ranked digest, a verdict record equal to the digest in the job record, every binding above and a passing verdict whose caps equal the job caps. Any other item is `needs_review` (`restored_after_restart`; `restored_recheck` names the item); an unreadable candidate is `failed restored_candidate_unavailable` (as before).
- **Single `completed` writer** (`_terminal_for_verdict`; the AST test still passes). The store still refuses `completed` without `pass_proof`.

## Sibling sweep (decision 130)

| Path | Result |
|---|---|
| restored choice | fixed (A2-1) |
| restored timer | pop, then `try` around re-check and apply; any error ends `failed internal_error` (unchanged rule, now with a test) |
| live choice (`select`) | the pending entry is popped before `_conclude`; a guard was added, so an error ends `failed internal_error` like the live timer (test) |
| live timer | already guarded |
| `cancel` (restored, live pending, running) | the only awaits before the pop are `get` and `request_cancel`; after the pop only `_finalize`, which never raises. Safe (test: restored cancel frees the slot) |
| `aclose` | drops owners on purpose; the jobs stay open and the next start restores them (existing test) |
| config change | at restore (`_restore_wait`, `_finalize`) and again at the choice (head compare) |
| `start()` twice | a known wait is skipped, so no timer leaks (test) |
| `_reap_stranded` | swallows (unchanged) |
| verdict-record write | a failure is logged and the job continues; a restart then only reviews (test) |
| field coverage of `_terminal_for_verdict` | job id, ledger, prompt, references, candidate digest, caps, status: each is bound by a tamper case; the cap case has a pass variant and a non-pass variant |

## Configuration audit delta

Configuration impact: no new setting, no schema change, no profile change (golden profile digests unchanged; the golden test passes). Reason: the changes are lifecycle and evidence rules.

| Value | Where | Class | Test |
|---|---|---|---|
| `VERDICT_RECORD_SCHEMA = "generation_verdict_record_v1"`, artifact kind `verdicts` (already allowlisted in the store), `_ITEM_CANDIDATE`, record keys | `generation_pipeline.py` | protocol-bound | attempt3 schema and tamper cases |
| 503 `restored_recheck_unavailable` | `generation_pipeline.py` | protocol-bound | transient error tests |
| declared format `NATURAL_LANGUAGE` for generation prompts | `generation_planning.py` | protocol-bound (user decision 247, not a deployment choice) | planner and runtime tests |
| selection deadline, interruption policy, config digest | existing settings | configurable (unchanged) | existing override tests |

No literal is classified `defect`.

## Mutants (copied allowlist tree, focused tests, `-n 2`, slot limiter)

| Mutant (changed line) | Result |
|---|---|
| M1 pop the wait before the re-check (A2-1 back) | killed |
| M2 verdict-record digest not compared to the job record | killed |
| M3 request digest not compared | killed |
| M4 planner ids not compared | killed |
| M5 stored rank order not compared | killed |
| M6 head configuration not compared at the choice | killed |
| M7 live selection not guarded after the pop | killed |
| M8 pass allowed with another reason code | killed |
| M9 generation prompts declared TAGS again | killed |
| M10 `failed_seeds` lists stored seeds (A2-4) | killed |
| M11 retrieval stop flag not set (A2-3) | killed |
| M12 demoted pass keeps its result (A2-2) | killed |
| M13 `verdict_record_sha256` never recorded | killed |

Known equivalent: dropping the `unverifiable`/`violated` terms of the pass-allowlist check in `_restored_verdict` is redundant given the count-sum and `satisfied == total` checks; kept as defence in depth.

## Checks run

| Check | Result |
|---|---|
| `ruff format --check` (10 changed Python files) | `10 files already formatted` |
| `ruff check` (same files) | `All checks passed!` |
| `mypy` (project config) | `Success: no issues found in 245 source files` |
| Delta pytest (jobs, jobs_api, pipeline, attempt2, attempt3, config, failures, properties, runtime, wiring, planner, retrieval, run, automatic_config, r3_gen_8gb_profile, claude_escalation), slot limiter, `-n 2` | `710 passed in 131.61s` |
| Wider group (the above plus retrieval attacks/config/service, registry, references, keyword gate, acceptance, verification, auto_reference_client, off_golden, test_config), before the last two test additions | `1808 passed, 2 warnings` |
| Properties under `--hypothesis-profile=explore` | `20 passed` |

LF endings verified (no CR in any changed file).

## not_run

- Live generation, VLM, DINO, Claude, any service (no network, GPU or credentials); doubles only, labelled.
- Windows plus Ubuntu CI dispatch; full suite (worktree policy); `test_auto_reference_authority`, `test_auto_reference_use_guard` (known hang).
- An API-level test of the 503 (the router passes `GenerationPipelineError.status` through; the service test pins the code and status).
- Mutants beyond the 13 listed.

## PM decisions pending user review

1. **Unreadable or mismatching candidate bytes on a restored wait stay `failed restored_candidate_unavailable`**, not `needs_review`. The user text says every mismatch ends `needs_review` "as now", but the behaviour as now for a candidate that cannot be read back is `failed` (nothing reviewable remains). Say if `needs_review` is wanted.
2. **R-244 as implemented:** the VLM planner cannot take explicitly typed segments (planner contract), so every generation prompt is declared natural language. Effect: kinds a user typed (`entity:cat`) are not used as bindings in generation; the VLM classifies them. A VLM failure on such a prompt gives an untrusted ledger as for any prompt. Caller-enhanced keyword planning also goes through the planner for tag-style prompts (within `enhanced_keyword_budget_calls`).
3. **Integrity, not origin:** the restored pass rests on unkeyed digests in the same store. Someone who can rewrite the database row, the artifact file and its row consistently can forge a pass for a restored wait. This is the trade of decision 247 item 8; a keyed MAC would need a project secret and is not built.
4. A verdict record that cannot be stored does not fail the job: the wait stays valid and only reviews after a restart.
5. **A running job already past its deadline at restart ends `timed_out`** (kept, PM decision 7; decision 247 says an interrupted stage fails, and `timed_out` is also a terminal non-pass).

## Residuals

- Cancel racing the selection timer of a wait that the timer already popped lets the timer conclude (same as the live path; exactly one terminal state wins).
- `waiting_selection_jobs` is bounded by `max_recovery_jobs`; waits beyond the bound stay unrestored until a later start (unchanged note from the a2 review).
- Unchanged: `generation-run` calls `service.start()`; correction answers 403 for foreign jobs, generation 404.

## Handoff

- **Current status:** attempt 3 complete locally, staged with `git add`, no commit.
- **What was already done:** the list above, tests, mutants, `configs/README.md`, docstrings of `generation_jobs.py` and `generation_pipeline.py`.
- **What the next agent must do:** review the delta only (each fix, no regression in the changed lines); triage the five PM decisions; the PM updates the index, notes and lessons at acceptance.
- **What must not be repeated:** the 710-test delta and the 13 mutants on these bytes; do not name `GenerationJobState.COMPLETED` outside `_terminal_for_verdict`; keep LF endings; do not send a fully typed tag prompt to the planner (it raises).
