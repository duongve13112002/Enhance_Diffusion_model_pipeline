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
