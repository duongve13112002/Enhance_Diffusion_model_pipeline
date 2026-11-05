# R3_TEST_UI: test UI for the generation, edit and generate-then-edit flows (R-267, decision 542)

User words: "tui muốn có một UI để test 2 flow hoạt động nữa nha"; "Các gợi ý của bạn ok nha nhớ cho vô thành 1 requirement á" (1A-5A of `q-20261030-test-ui`).

## Requirement (verbatim scope: tasks/REQUIREMENTS.md R-267)
Own small FastAPI service, plain HTML, no heavy new library, loopback only (SSH tunnel on a rented host); calls the pipeline services through their network APIs like the e2e driver. Flows: generation, edit (upload + prompt), generate-then-edit of the just-generated image. Result: final image + expandable details (rewritten prompt, references sent, planner requirement list, verifier verdict, per-step timings). Model/provider chosen from existing validated profiles (dropdown, no free parameter editing); a paid-call profile shows remaining calls and needs an explicit confirm click. User records "intent met / not met" + note per result, stored under `runs/` as user labels for R-261.

## This attempt: Step 0 only (decision 336)
Write `## Step 0` here: unknowns, at most 5 ranked questions (each with a recommended answer and why), and a plan with a checkable finish line: modules/files, how it reuses the e2e driver (`scripts/r3_e2e/`) and existing service clients instead of re-implementing them, profile listing/validation, paid-call ledger read (remaining calls) and confirm gate, label storage format and how R-261 reporting reads it, loopback bind + service-key handling, concurrency (two runs at once), lifecycle (no service left running), tests (CPU, labelled doubles), Configuration impact, Research evidence table. Then STOP; the PM reads the plan before any code.

## User answers (2026-10-31, `q-20261031-test-ui-plan`)
"Ok hết nha nhưng với 5 thì bạn cho tui 1 cái config dùng haiku nha tui sẽ cho chi phí sau nha": 1A (new HTTP edit client), 2A (full details: add read-only details to the services; FLUX requal + 2 reviewers), 3A (ledger read on the service host, unreadable = refused), 4A (labels in `runs/test-ui/`, R-261 only via export). 5: the 8 GB set PLUS one Haiku profile entry; its call count/cost comes from the user later, so the entry ships with no window granted and the paid gate refuses it (fail closed) until the user's go sets the window.

## Step 0 (2026-10-31, scout, read-only; nothing run, no code)

Citations are `file:line` at base `a266cd91`. "Assumption" = not verified in code.

### 1. Unknowns and failure modes
| # | Finding | Evidence |
|---|---|---|
| U1 | **Edit has no network client.** The driver's edit path is in-process only (`edit_plan_needs_in_process`) and owns the correction store, so no `correction-serve` may share it. The route exists (`POST/GET /v1/correction/jobs`, `/deliverable`) but its only client is the loopback-only synchronous smoke harness `JobsClient` (receipt only). Generation does have a client: `HttpGenerationService`. | `run_generation_e2e.py:1924-1931`; `edit_e2e_service.py:1-22,170-207`; `correction_jobs_api.py:1167,1205,1247`; `wp8_live_io.py:473-563`; `generation_http_client.py:493` |
| U2 | **Detail panel is only partly served.** The generation job record has `planner`, `prompt`, `reference_send`, `retrieval.reference_trim`, `verifier`, `reference_verification`, `caps`, `result`, plus timing via `timing_document`. It holds only `enhanced_prompt_sha256` / `generator_prompt_sha256`, **not the rewritten prompt text**; `lineage` content is unread (assumption). The edit HTTP receipt has state, reason, `partial_result`, `deliverable` (label headers incl. unmet requirement ids), `clarification`, `licence`; the requirement list, verifier verdict and `stage_timings` of an edit sit in the store's FINAL_REPORT and are in-process only (`EditOutputs.final_reports`). | `generation_pipeline.py:3430,3563-3570,3952,4178,4485`; `correction_jobs_api.py:2087-2103`; `edit_e2e_service.py:157-167`; `run_generation_e2e.py:715-731` |
| U3 | **Remaining paid calls live in server-host ledgers.** Claude: `ClaudeLedgerCounter` (`arm_window_status` window used/ceiling/remaining, `usd_status`). Gemini VLM: `window_status`, `usd_status`. Gemini image calls have no ledger read, only the plan's `gemini_success_budget` counted from job records. HTTP mode reads no ledger today. | `run_generation_e2e.py:686-712,1717-1752,1853-1856`; `claude_call_ledger.py:166-182,703,945`; `gemini_vlm_ledger.py:590-606` |
| U4 | **R-261 binding.** The user-verdict file `judging-user-verdicts/1` must name `run_id` and `report_digest` (hash over every case's `terminal.json`), else `verdicts_bound_to_other_run`. A label saved right after one result cannot hold the final digest; the digest function is private (`_digest`). | `judging_report.py:172-176,460,498-526` |
| U5 | **Loopback is not a browser boundary.** A web page can POST to `127.0.0.1` (cross-site request) or reach it via DNS rebinding; each run can spend paid calls or GPU time. | design risk, no code |
| U6 | Profiles are runtime config + client config pairs (e.g. `r3-gen-8gb-correction.example.yaml` + `...-client.example.yaml`); how the Vast overlays compose into a runnable pair is unread (assumption). `tests/unit/test_tracked_config_sweep.py` will read any new profile file (its rules unread). | `configs/evaluation/r3-gen-8gb-correction-client.example.yaml:1-31` |
| U7 | Two overlapping runs: `run_plan` creates one run folder per run id and `HttpGenerationService` is shared per profile; overlap on the service is what s8 wants, but UI-side admission and cancel-on-shutdown are not yet defined. | `run_generation_e2e.py:1374,1788-1836` |

### 2. Questions (ranked; each with my recommendation)
1. **Edit transport.** Recommend a new `src/image_correction/correction_http_client.py` that implements the driver's `EditServiceLike` over `/v1/correction/jobs`, built like `generation_http_client` (strict settings, key file, bounded reads, same idempotency key on resend, no redirect). Why: R-267 and s8 ask for network calls, the in-process path locks the store against a running `correction-serve`, and two overlapping runs need a service. Alternative (in-process edit) is smaller but breaks both.
2. **Detail fidelity.** Recommend v1 shows what the contracts expose today and prints "not exposed by the service" for the rest (rewritten prompt text; for edits the requirement list, verifier verdict, stage timings), never blank or invented. A follow-up task adds a read-only details block to the services if you want them. Alternative: put that service change in this task (touches `correction_jobs_api` and generation record: high-risk, 2 reviewers, qualified-evidence scope).
3. **Where the UI runs and how "remaining calls" is read.** Recommend: on the same host and project root as the services (laptop for 8 GB; the rented host behind your SSH tunnel), reading the ledgers read-only from the validated profile. A paid profile whose ledger cannot be read is refused (fail closed), never shown as "unknown, allowed". Alternative: a service-side `remaining` field, which needs a service change.
4. **Are UI labels R-261 evidence?** Recommend no by default: they live in `runs/test-ui/` as an ad-hoc cohort outside the 30-jobs-per-flow denominators; you or the PM promote a chosen run by exporting it to `judging-user-verdicts/1`.
5. **Initial profile list.** Recommend the 8 GB set only (generation, edit, generate+edit) with no paid entry committed. Paid entries (Claude Haiku arm, Gemini) are added later by config only, each with your go and call count (CLAUDE.md s10).

### 3. Plan
**Files (build step order):**
1. `src/image_correction/correction_http_client.py` (+ settings model, example client YAML): `submit_edit/get/cancel/outputs` over HTTP; `outputs` maps the receipt, deliverable bytes and label headers into `EditOutputs`, with fields the service does not expose set to `None`, not `[]`.
2. `src/image_correction/test_ui/` (pure, no script import): `settings.py` (strict frozen model, no source defaults), `profiles.py` (load and classify), `paid_gate.py`, `labels.py`, `app.py` (FastAPI factory, driver injected), `page.html` (plain HTML + vanilla JS, no CDN, `<details>` panels).
3. `scripts/r3_e2e/test_ui_serve.py`: entry point. It loads the driver from the sibling file with the importlib pattern of `run_followup_edits.py:61-75` (scripts are not packages), builds the app, runs uvicorn, and has an `export-labels` subcommand.
4. `configs/evaluation/r3-test-ui.example.yaml`; `docs/` + `scripts/r3_e2e/README.md` + `configs/README.md` lines at acceptance only.

**Driver reuse (no re-implementation):** each click builds a one-case `RunPlan` (`CaseSpec`/`EditCaseSpec`, `run_generation_e2e.py:210-246`) and calls `run_plan` (`:1374`) with `HttpGenerationService` or the new edit client. This gives the same submit-once/idempotency key, bounded deadlines, cancel-on-deadline, and evidence files (`environment.json`, `<case>/terminal.json|job.json|timing.json|calls.json`, `run-summary.json`) under `runs/test-ui/<run_id>/`, so `judging_report`/`method_comparison` read UI runs unchanged. Server/profile identity is checked as the driver does (`_start_http_service`, `server_profile_mismatch`, `:1788-1836`). Generate-then-edit: step 1 is a generation run; the user then types the edit prompt; step 2 writes the just-delivered bytes (`deliverable_bytes`, digest-checked) as the edit source and runs an edit case, linked by `flow.json` (`parent_run_id`). Uploaded sources are size/type/pixel-checked against the profile's service limits (`read_encoded_image_header`) and stored under the run folder.

**Profiles:** the UI settings list entries `{id, label, flows, runtime_config, generation_client, edit_client, plan numbers}`. Each is validated at startup with `load_runtime_settings` and the client loaders (invalid = startup refusal naming the entry); reachability and server digest are checked lazily (`ready | unreachable | profile_mismatch`). The page shows a dropdown of labels only; the request carries the profile id, prompt, image and nothing else.

**Paid gate:** paid surfaces are *derived* from the validated settings (Claude escalation/arm, Gemini generator or VLM, `edit_cloud_refusal`), never hand-declared; unclassifiable = treated as paid. `GET /api/profiles/{id}/paid` reads the ledgers read-only and returns remaining calls (and USD where the ledger gives it) plus a single-use confirm token bound to profile and count. `POST` re-reads at submit and refuses on a missing/stale token, an unreadable ledger, or remaining below the run's worst case (derived from settings). `allow_cloud` is only ever set from that confirmed path.

**Labels / R-261:** `runs/test-ui/<run_id>/user-label.<n>.json`, schema `test-ui-user-labels/1`: `{run_id, case_id, flow, verdict: intent_met|intent_not_met, note (judging_report note limit), labelled_at, terminal_sha256}`; create-only, newest revision wins, none overwritten. `export-labels --run` writes `judging-user-verdicts/1` (met→pass, not_met→fail) with the run's `report_digest`; this needs a public digest helper in `judging_report.py` (changed module: `tests/unit/test_judging_report.py` joins the set). The test is that `judging_report --user-verdicts` accepts the export.

**Loopback and keys:** `bind_host` must be a canonical loopback IP literal (reuse `endpoint_is_loopback`; `localhost`, `0.0.0.0`, mapped/scoped IPv6 refused), port from config. POST needs a Host allowlist, same-origin `Origin`, and a per-process CSRF token from the page; no CORS, no docs routes (`correction_jobs_api.py:1108-1115`). Service keys are loaded only by the existing client loaders from `.secrets` direct children; responses and errors carry fixed codes, never keys, paths or bodies.

**Concurrency and lifecycle:** one asyncio task per run, a registry with a configured `max_concurrent_runs` (beyond it: 429, no silent queue); one lazily opened service client per profile. Shutdown cancels in-flight runs through the driver's cancel path (bounded by `cancel_grace_seconds`), closes every client, and leaves no task. The UI starts no model, server or subprocess; the services run separately.

**Tests (CPU; labelled doubles; no network, GPU or paid call):** new `tests/unit/test_test_ui_*.py` and `test_correction_http_client.py` using `httpx.ASGITransport` (no socket; to verify at httpx 0.28.1 before use) and labelled fake services: settings refusals; profile load/invalid; flows (generation, edit, generate+edit incl. digest bind); paid gate (no token, stale token, unreadable ledger, low remaining, happy path); label revisions and export accepted by `judging_report`; CSRF/Host/Origin refusals; non-loopback bind refusal; two overlapping runs; shutdown leaves nothing; Hypothesis properties on the profile id / run id / path-containment grammars. Existing sets to run: `tests/unit/test_r3_e2e_generation_driver.py`, `test_r3_e2e_generation_http.py`, `test_r3_e2e_edit_driver.py`, `test_edit_e2e_service.py`, `test_generation_http_client.py`, `test_judging_report.py`, every other test importing a changed module (grep at build), and `test_tracked_config_sweep.py` + `test_profile_reader_strictness.py` for the new profile and client YAMLs. Targeted mutants (3-10) on the paid gate and the label digest binding.

**Finish line (checkable):** (a) each new/changed test file passes under the limiter; (b) the profile list shows only validated entries and an invalid one refuses start; (c) a paid profile cannot start without the confirm token and refuses on an unreadable ledger; (d) a fake-service generation, edit and generate+edit each produce driver-format evidence plus a label that `judging_report` accepts after export; (e) a non-loopback bind and a cross-origin POST are refused; (f) `ruff format --check`, `ruff check`, `mypy` on changed files; (g) the Configuration audit rows below each have an override and a refusal test; (h) all `.tmp/` scratch removed, nothing left running. **Not run by this build:** live GPU/service runs, paid calls, Windows+Linux Actions dispatch (PM, at acceptance).

### 4. Configuration impact (R-267, s5)
New strict profile `configs/evaluation/r3-test-ui.example.yaml`, every field required, no source default: `bind_host`, `port`, `profiles[]` (id, label, flows, runtime config, generation client, edit client), per-profile plan numbers (job/run deadline, cancel grace, poll interval, cooldown, success budget), `max_concurrent_runs`, `max_upload_bytes`/pixels (from the service limits, not duplicated), `runs_subdir` (`runs/test-ui`), label note limit, confirm-token lifetime, `allowed_origins`. New client YAML for the edit client (`url`, `expected_service_id`, `api_key_file`, `allow_remote_endpoint`, timeouts, retry, byte limits), same validation as `r3-gen-8gb-correction-client.example.yaml`. Models, devices, provider calls, workers and precision are *not* touched: they stay in the listed runtime profiles. Paid-call caps stay in the existing windows/ledgers; the UI reads them and adds no cap of its own.

Planned audit rows (each needs an override and a refusal test): bind host/port; profile list entry (valid/unknown id); per-profile plan numbers; `max_concurrent_runs`; upload bounds; runs subdir containment (outside root refused); confirm-token lifetime; allowed origins; edit-client endpoint/key/TLS/timeouts/byte limits. Retained literals to classify: schema ids and route paths (protocol-bound), label verdict names (protocol-bound), CSRF header name (protocol-bound), run-id/case-id grammars (protocol-bound, shared with the driver), `ACTOR_ID` reuse (protocol-bound).

### 5. Research evidence (existing notes and code; no new external research needed)
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| How does the driver run and bind evidence? | `run_generation_e2e.py:1-43,1061-1203,1374,1788-1836,1985-2030` | raw | as in sections 1 and 3 | source-verified |
| Which services have a network client? | `generation_http_client.py:1-17,493`; `correction_jobs_api.py:1167-1247`; `wp8_live_io.py:473` | raw | generation yes; correction jobs no (U1) | source-verified |
| What does the generation record expose? | `generation_pipeline.py:3430,3563-3570,3952,4178,4485` | raw (keys only) | no rewritten prompt text; `lineage` content unread | source-verified / assumption |
| How are paid windows read? | `claude_call_ledger.py:166-182,703,945`; `gemini_vlm_ledger.py:590-606`; `run_generation_e2e.py:1717-1752` | raw | read-only status calls exist; Gemini image calls only via plan budget | source-verified |
| User-verdict binding for R-261 | `judging_report.py:172-176,446-469,498-526` | raw | digest-bound, private `_digest` | source-verified |
| Dependencies | `requirements.txt` (fastapi 0.141.1, uvicorn 0.52.4, httpx 0.28.1, python-multipart 0.0.32) | raw | no new library needed | source-verified |
| `httpx.ASGITransport`, Starlette `Request.headers`/lifespan behaviour at these versions | installed httpx 0.28.1, starlette 1.6.0; `tests/unit/test_test_ui_app.py`, `test_correction_http_client.py` | run | ASGITransport does not run lifespan: the tests drive `app.router.lifespan_context(app)` themselves; the guard is a pure ASGI middleware, so headers are read from the ASGI scope | tested (CPU, in-process) |
| Vast overlay composition into a runnable profile pair | `configs/overlays/vast-*.yaml`, `tool_config.py` | not read | not needed: the UI takes two finished runtime profiles per profile entry and composes nothing (U6 resolved by 1A/5) | not applicable |
| Does the correction service expose a profile digest on the edit route? | `correction_jobs_api.py` `/v1/service-info` | raw | only a service id on a served profile; the edit client binds identity by that id (declared in the docs) | source-verified |
| Real `correction-serve` with the new edit and details routes | none | not run | the routes are exercised through ASGI only; a live service was never started | not_run |

**Not done here:** no code, no profile, no Git write, no network or paid call, `.secrets/` not opened. The in-flight `r3-v20-enh` schema change is not depended on.

## Attempt 1 (2026-11-05, checkpoint: STOPPED before code, two blockers for the PM)

No code, config or test was written; nothing ran except read-only inspection. Head `8006f97b`.

### Blocker 1: the HTTP correction route cannot create an edit job (Step 0 premise U1/Q1 is wrong)
`CorrectionJobDispatcher.submit` refuses unless `(request.edit_job is not None) == edit_entry` (`correction_jobs_api.py:429-435`, decision 562). The only HTTP route `POST /v1/correction/jobs` calls `dispatcher.submit(envelope, source, actor_id, user_mask)` with the default `edit_entry=False` (`:1175-1200`), so it refuses an `edit-v1` request (generic `422 correction_submission_invalid`), and an unmarked request is a plain correction job, not the edit flow the driver measures. The sole `edit_entry=True` caller is the in-process `CorrectionEditService.submit_edit` (`edit_e2e_service.py:240-241`). There is no HTTP Images-Edit entry on the correction service (`rg edit_entry|edit-v1 src`: only these two files for the entry). A client over `/v1/correction/jobs` (1A) would therefore run a different pipeline. It needs a new HTTP edit entry in `correction_jobs_api.py`, or the in-process edit path.

### Blocker 2: `correction_jobs_api.py` is inside four qualified-evidence digests
Listed in `IMPLEMENTATION_FILES` of `flux2_private_http.py:400`, `images_edit_served_evidence.py:422` (micro-batch, capacity-one, global-edit scopes), `qwen21_qualification.py:513`, `gemini_reference_smoke.py:313`; each manifest's `implementation_sha256` hashes the file bytes (`flux2_private_http.py:845-853`). Any edit (2A details block, new edit route) moves them: FLUX/Qwen/served/Gemini-reference requalification. Per the brief I stopped. `generation_pipeline.py` and `generation_jobs_api.py` are not in those lists (grep of the lists); the import closure is not yet proven by running `test_evidence_hash_scopes`.

### Finding 3: the generation record deliberately holds no prompt text (2A)
`GenerationSubmission.record_document` keeps digests and lengths, "never their text ... so a caller can never grow the record (F2)" (`generation_pipeline.py:587-590`); `record["prompt"]` holds sha256 only (`:3563-3570`); the text lives only in the stage artifact `prompt` written by `_store_prompt` when `self._resume` is set (`:3576-3577`, `generation_resume.py:263-282`), purged with the prompts. Putting text in the record contradicts F2 and retention. Options: a read-only details route reading the stage artifact (needs the artifact stored on every job, a store-write change) or leave the text out. Needs a PM/user decision.

### Citation re-verification at `8006f97b`
Unchanged: `generation_pipeline.py` 3430, 3563-3570, 3952, 4178, 4485; `run_generation_e2e.py` 1374, 1788, 1924-1931, 1717; `wp8_live_io.py:473`; `generation_http_client.py:493`; `judging_report.py` (src) digest binding at 460. Moved: correction routes `1167/1205/1247` -> `1175/1213/1255`. `httpx.ASGITransport(app, raise_app_exceptions, root_path, client)` at 0.28.1 (signature read); that it does not run lifespan is httpx's documented behaviour, not read in source here (tests will drive `app.router.lifespan_context`). FastAPI 0.141.1, starlette 1.6.0, uvicorn 0.52.4 imported fine.

### PM decision (2026-11-05, answers to the three blockers; user's 2A: "put that service change in this task ... high-risk, 2 reviewers, qualified-evidence scope")
- Option 1 approved: ONE change to `correction_jobs_api.py` adds `POST /v1/correction/edit-jobs` (`dispatcher.submit(..., edit_entry=True)`, same auth, limits, caps, error shapes) plus the read-only details block. Moving the four `implementation_sha256` digests is accepted. No qualified manifest or `runs/` evidence is re-pinned here: every failing digest/pin test is listed below with its cause for the PM's single requalification at the final head; pure unit-test goldens of the changed file are updated with a stated cause.
- Rewritten prompt text: no new artifact per job, no text in `record_document` (F2 stays); the UI shows "not exposed by the service" in that slot until the user answers the retention question (in-memory while live / stored stage artifact with the same purge / leave out).
- Everything else of 2A (edit requirement list, verifier verdict, stage timings) is built from data the services already hold.

### Progress log (attempt 1, second turn)
- Baseline `test_evidence_hash_scopes` (before the change): 96 passed. After: all pass (the closure is unchanged, no new module imported by `correction_jobs_api`); only the byte digests of the four manifests move (no test pins their value; the PM's requalification re-derives them).
- A done (code): `correction_jobs_api.py` `_submit_job(request, edit_entry)` shared by `POST /v1/correction/jobs` and new `POST /v1/correction/edit-jobs` (`dispatcher.submit(..., edit_entry=True)`); new read-only `GET /v1/correction/jobs/{id}/details` (schema `correction-job-details/1`: `verdict` from the stored automatic disposition, `requirements` = per-check id/status/verifier evidence + kind/text from the route authorization's reviewed plan when readable, `preservation`, `stage_timings`; each part `null` when unreadable). The receipt model is untouched (receipt bytes unchanged). No new tunable. Prompt-text slot stays "not exposed" (PM decision 3).
- A tests: new `tests/unit/test_correction_edit_route.py` (9 passed); pure golden updated with cause: `tests/fixtures/r3_depth_inventory.json` gained 3 BOUNDED rows for the 3 new `loads_bounded` sites in `correction_jobs_api.py` (`test_json_depth.py` 151 passed).
- Edit client note: the jobs app exposes `GET /v1/service-info` (`{"service":"correction",...}`) only on a served profile, and no runtime-config digest, so the edit client binds identity by service id only (assumption on real `correction-serve`, not exercised live).
- Design (B): package `src/image_correction/test_ui/` (settings, profiles, paid_gate, labels, runs, app, page.html); edit client `src/image_correction/correction_http_client.py`; glue + entry `scripts/r3_e2e/test_ui_serve.py` (loads the driver by importlib; builds a one-case `RunPlan`; wraps the service to track job ids so shutdown cancels remote jobs).

### Progress log (attempt 1, third turn)
- Batch b1 of the `correction_jobs_api`-importing tests: 711 passed (795 s) after part A. The remaining files of `rg -l correction_jobs_api tests` still to run in batches.
- B1 done: `src/image_correction/correction_http_client.py` (`HttpEditService`, `CorrectionHttpClientSettings`, `load_correction_http_client_settings`) + `configs/evaluation/r3-edit-8gb-correction-client.example.yaml`; `tests/unit/test_correction_http_client.py` 51 passed (settings required/override/refusal, identity, marked request + idempotency key, lost-reply resend vs reused run id, ambiguity = `EditServiceError`, no redirect, id grammar, receipt/deliverable/label/digest checks, real edit + details routes through ASGI).
- B2 done: `judging_report.report_digest(run_dir, cases_data=None)` (same digest `build_report` binds); package `src/image_correction/test_ui/` = `settings.py`, `ids.py`, `paid_gate.py`, `labels.py`, `runs.py`, `app.py`, `page.html`; `configs/evaluation/r3-test-ui.example.yaml` (profiles `local-8gb` and `haiku-primary-arm`, the latter `paid.window_decision: null` = no window granted, runtime profile `configs/local/r3-test-ui-haiku.local.yaml` not shipped). Tests: `tests/unit/test_test_ui_core.py` (131 passed, 1 skipped: symlinks unavailable) and `tests/unit/test_test_ui_app.py` (42 passed, 1 skipped).
- Still to do: glue `scripts/r3_e2e/test_ui_serve.py` (driver backend, tracked services, window reader, `export-labels`), its test, docs at acceptance, remaining suites, mutants, lint, Configuration audit, failing digest list, Research evidence, cleanup.

### Configuration audit (attempt 1; R-267, decision 542)
Every row: validated config, example/profile, a non-default override test, a refusal test. Tests live in `tests/unit/test_test_ui_core.py` (UC), `test_test_ui_app.py` (UA), `test_test_ui_serve.py` (US), `test_correction_http_client.py` (CH), `test_correction_edit_route.py` (ER).

| Row | Config key(s) | Example / profile | Override test | Refusal test |
|---|---|---|---|---|
| UI contract, bind | `contract`, `bind_host` (loopback IP literal), `port` | `r3-test-ui.example.yaml` | UC `test_non_default_values_are_accepted` | UC `test_every_ui_setting_must_be_declared`, `test_an_unsafe_or_incomplete_ui_configuration_is_refused` (non-loopback bind, port out of range, missing field) |
| Host / Origin guards | `allowed_hosts`, `allowed_origins` | same | UC non-default; UA `test_a_foreign_host_is_refused_whatever_the_method` | UA `test_a_state_changing_request_needs_origin_token_and_json`, `test_cross_site_fetch_metadata_is_refused_even_for_a_read` |
| Concurrency | `max_concurrent_runs` | same (1) | UA `test_two_overlapping_runs_both_run_when_the_cap_allows_it` | UA `test_runs_beyond_the_cap_are_refused_429_and_the_slot_is_reusable` |
| Prompt / upload / note / request bounds | `max_prompt_characters`, `max_upload_bytes`, `max_upload_pixels`, `max_note_characters`, `max_request_bytes` | same | UA `test_upload_size_and_pixel_bounds_are_settings`; UC `test_the_note_limit_is_a_setting` | UA `test_a_body_over_the_limit_is_refused_declared_or_streamed`, `test_an_invalid_run_request_is_refused_before_any_work` |
| Lifecycle | `confirm_token_lifetime_seconds`, `shutdown_grace_seconds` | same | UC `test_a_token_is_single_use_and_spends_the_allowance_until_released`, UA `test_shutdown_cancels_every_run_cancels_remote_jobs_and_closes_the_backend` | UC `test_the_gate_needs_a_positive_lifetime`, `test_an_expired_foreign_or_unknown_token_is_refused` |
| Storage root | `runs_subdir` (under the project root) | same (`runs/test-ui`) | UA fixtures use a tmp root | UA `test_the_manager_refuses_a_root_outside_the_project`, UC `test_contained_child_*` |
| Profile list | `profiles[]` id, label, flows, runtime profiles, client configs | both profiles in the example | UC `test_non_default_values_are_accepted` | UC `test_every_profile_setting_must_be_declared`, `test_duplicate_profile_ids_are_refused`, `test_an_unsafe_profile_is_refused` |
| Per-profile plan numbers | job/run deadlines, cooldown, `success_budget`, seed, generator id, geometry, `allow_cloud`, `edit_policy`, `edit_provider_profile_id` | same | US `test_a_profile_override_reaches_the_plan` | UC profile refusals; US plan-document tests (driver parser accepts, states every permission) |
| Paid gate | `paid.provider`, `paid.window_decision`, `paid.calls_per_run` | `haiku-primary-arm` (`window_decision: null`, 60 calls) | UC `test_a_token_is_single_use_...`, UA `test_a_granted_paid_profile_runs_once_per_token_and_releases_its_allowance` | UC `test_the_shipped_haiku_entry_has_no_window_and_is_always_refused`, `test_an_unusable_window_refuses_with_one_fixed_code`, `test_the_window_is_read_again_when_the_token_is_spent`; UA `test_a_failed_paid_admission_keeps_no_reservation`; US `test_the_window_reader_refuses_a_profile_without_a_granted_claude_window` |
| Labels | note limit, labels root under `runs_subdir` | same | UC `test_a_label_is_create_only_and_the_newest_wins` | UC `test_an_invalid_label_is_refused_and_stores_nothing`, `test_an_export_refuses_a_label_whose_evidence_changed` |
| Edit client | `contract`, `expected_service_id`, `url`, `allow_remote_endpoint`, `api_key_file`, `tls_ca_bundle_file`, three timeouts, `retry_backoff_seconds`, `max_attempts`, `max_receipt_bytes`, `max_image_bytes` | `r3-edit-8gb-correction-client.example.yaml` | CH settings override test | CH settings required / refusal tests (missing, non-HTTPS remote, key file outside `.secrets/`, deadline cannot cover retries) |
| Edit route (service) | none (no new tunable; reuses the job API limits, auth and caps) | n/a | ER `test_the_edit_route_*` | ER wrong-marker / unmarked-request refusals |
| Details route (service) | none (read-only view of data the service holds) | n/a | ER details tests | ER foreign / unreadable disposition returns `null` parts |

Models, devices, dtype, VRAM, workers, steps, guidance, provider paths and caches are **not** touched: they stay in the runtime profiles the UI profiles name; the UI starts no model or service. Paid-call caps stay in the existing windows and ledgers; the UI adds none (`calls_per_run` is the profile's reservation against a window it reads, and an unbounded or unreadable window is refused).

Retained literals in the changed path:
| Literal | Class | Reason |
|---|---|---|
| contract ids (`r3-test-ui/1`, `correction-edit-jobs/1`, `r3-test-ui-label/1`, `correction-job-details/1`), `edit-v1` marker | protocol-bound | wire / schema names |
| flows `generation`, `edit`, `generate_edit`, `CASE_ID = "case-1"`, stage suffixes `-g` / `-e` | protocol-bound | the three flows of R-267; one case per run, driver case grammar |
| run / case / profile id grammars, label file name grammar | protocol-bound | shared with the driver and R-261 (`run_id == run_dir.name`) |
| label verdicts `pass` / `fail`, criteria `T4` / `T5` / `T7` and values | protocol-bound | `judging-user-verdicts/1` vocabulary |
| CSRF header `x-ui-token`, CSRF / token entropy bytes | protocol-bound / safety-bound | header name; token entropy |
| `_MAX_JSON_BYTES`, `_MAX_LISTED_RUNS`, `_MAX_IMAGES_PER_RUN`, `_MAX_LABEL_BYTES`, label retry count 64 | safety-bound | bounded parsers and listings, not deployment choices |
| `_REGISTERED_SET` wording on the page | artifact-bound | the pre-registered set text the user judges against |
| former `max_attempts le=16` (client) and `calls_per_run le=100_000` (paid profile) | defect, removed | source ceilings on user choices (decision 315); only the lower bound `ge=1` stays; the window's own ceiling bounds the calls, the request deadline bounds the retries (validator) |
| `port le=65_535` | protocol-bound | TCP port range |

### Verification (attempt 1, fourth turn; all through `test_slot.py`, `-n 2`, absolute venv interpreter)
| Set | Result |
|---|---|
| New: `test_test_ui_core` (131), `test_test_ui_app` (42), `test_test_ui_serve`, `test_correction_http_client` (51), `test_correction_edit_route` (9) | 246 passed, 2 skipped (symlinks unavailable on this host); final focused re-run with `test_ledger_fold_carrier` and `test_config_key_effect`: 341 passed, 2 skipped |
| Step 0 list + `test_json_depth` | 770 passed, 2 skipped, then 1 failed (`test_closed_capability_inventory`, cause below); after the fix `test_json_depth` 151 passed |
| Every test importing `correction_jobs_api` (b1, b2a, b2b) | 765 + 499 + 616 passed; 1 failed (`test_only_the_images_edit_entry_passes_edit_entry_true`, cause below), fixed, 5 passed |
| Digest-pin suites (`test_object_fit_config`, `test_call_limit_null`, `test_auto_reference_off_golden`, `test_vlm_provider_neutral`) + `test_config_key_effect` | 889 passed, 2 failed (cause below); `test_config_key_effect` 24 passed after the fix |
| `test_evidence_hash_scopes` | 96 passed (baseline 96) |
| `configs/` sweep (`rg -l "configs/" tests`, files not run above, 6 slices of 65) | 3571 + 4245 + 9163 + 3788 + 5136 + 1581 passed, 90 skipped, 0 failed. 4 collection errors in slice 0 are `tests/fixtures/precision_*_probe.py`: fixture scripts my path filter did not exclude (Windows separators), not tests |
| Ruff check, `ruff format --check` ("20 files already formatted"), flake8, mypy (`Success: no issues found in 473 source files`) | clean on the changed files |

Foreground runs of b1 (864 s) and slices 0, 2, 4 (735 s, 635 s, 669 s) exceeded the 9-minute guide because the host was shared with other agents' test runs; none was killed.

**Pure goldens changed, with causes**
1. `tests/fixtures/r3_depth_inventory.json`: 3 BOUNDED rows for the new `loads_bounded` sites in `correction_jobs_api.py`, and 1 `yaml.load` row for `load_correction_http_client_settings` (same shape as `generation_http_client`).
2. `tests/unit/test_ledger_fold_carrier.py::test_only_the_images_edit_entry_passes_edit_entry_true`: the decision-562 guard listed one `edit_entry` caller; the PM-approved `POST /v1/correction/edit-jobs` is a second one. It now pins the exact four calls (callee and literal value), so any other caller still fails.
3. `tests/support/config_effect_allowlist.py`: `REVIEWED_UNREACHABLE` rows for `correction_http_client` and `test_ui*`, and `SKIPPED_ROOTS` rows for `CorrectionHttpClientSettings` and `UiSettings` (both are read only by `scripts/r3_e2e/test_ui_serve.py`, never by a served path).

**Failing digest / pin tests for the PM's requalification:** none failed. No test pins the byte value of `correction_jobs_api.py`; the four manifests (`flux2_private_http.py:400`, `images_edit_served_evidence.py:422`, `qwen21_qualification.py:513`, `gemini_reference_smoke.py:313`) record `implementation_sha256` of the file bytes, which moved with this change. Nothing under `runs/` or any qualified manifest was regenerated; the PM re-derives them at the final head. `test_evidence_hash_scopes` (96) shows the import closure is unchanged.

**Mutants** (scratch copy, focused tests, `-x`, 2 workers; all killed): M1 edit route passes `edit_entry=False` (`test_correction_edit_route`, `test_correction_http_client`: 2 failed); M2 token not single-use (1 failed); M3 `window_decision: null` no longer refused (1 failed); M4 label evidence drift ignored (1 failed); M5 label file opened with `O_TRUNC` instead of `O_EXCL` (1 failed); M6 foreign disposition accepted by the details verdict (`test_verdict_projects_the_stored_disposition_and_refuses_a_foreign_one`); M7 Origin check removed (1 failed); M8 reserved allowance ignored for overlapping runs (1 failed); M9 reused-job `200` accepted by the edit client (1 failed). M1's revert helper failed because the mutated text matched twice; M6 was re-run on a freshly copied file.

**Fixed while verifying:** removed two source ceilings on user choices (`max_attempts le=16`, `calls_per_run le=100_000`, decision 315); added `image_correction.test_ui` `page.html` to `pyproject.toml` package data.

**Open items / caveats for the PM and the user**
- The edit client binds identity by service id only (no profile digest on the edit route); the shipped generation example profile has the pipeline disabled, so a real run needs a local runtime profile; the Haiku entry has no window and no local profile (the paid gate refuses it by design).
- Symlink tests are skipped on this host (2 skipped); the page script is not executed by the CPU tests.
- Generate-then-edit needs the generation row to be a `deliverable_file` pass; the decision-485 source-approval check does not apply to a UI-generated edit source.
- `not_run`: any live service (`correction-serve` with the new routes, generation, edit), the paid gate against a real ledger, GPU, Windows+Linux Actions dispatch, symlink tests. The 2 reviewers and the FLUX/Qwen/Gemini requalification are the PM's.
- Docs: `scripts/r3_e2e/README.md` (Test UI section), `configs/README.md`, the example config header. `AGENTS.md`/`CLAUDE.md` unchanged.

### Options for the PM (superseded by the decision above)
1. Add `POST /v1/correction/edit-jobs` (calls `dispatcher.submit(..., edit_entry=True)`, same auth and limits) plus the read-only details block in ONE change to `correction_jobs_api.py`, with one requalification of the four manifests and 2 reviewers (the user accepted this cost in 2A). Then build the edit part of the UI on it.
2. Meanwhile build the transport-independent part (settings, profiles, paid gate, labels, guards, concurrency, generation flow); edit and generate+edit stay `unavailable` until option 1 lands.
3. In-process edit inside the UI (no service change, but it locks the store against `correction-serve` and cannot serve two overlapping edits): not recommended.

## AUTO PROGRESS 2026-11-05T23:54:14+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-test-ui):
  - `## r3-test-ui`
  - `M scripts/r3_e2e/run_generation_e2e.py`
  - `M src/image_correction/correction_jobs_api.py`
  - `M src/image_correction/edit_e2e_service.py`
  - `M src/image_correction/judging_report.py`
  - `M tasks/R3_TEST_UI_TASK.md`
  - `M tests/fixtures/r3_depth_inventory.json`
  - `?? configs/evaluation/r3-edit-8gb-correction-client.example.yaml`
  - `?? configs/evaluation/r3-test-ui.example.yaml`
  - `?? scripts/r3_e2e/test_ui_serve.py`
  - `?? src/image_correction/correction_http_client.py`
  - `?? src/image_correction/test_ui/`
  - `?? tests/unit/test_correction_edit_route.py`
  - `?? tests/unit/test_correction_http_client.py`
  - `?? tests/unit/test_test_ui_app.py`
  - `... 2 more lines`
- last changed files: `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-test-ui\tests\unit\test_test_ui_app.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-test-ui\tests\unit\test_test_ui_serve.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-test-ui\scripts\r3_e2e\test_ui_serve.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-test-ui\src\image_correction\test_ui\runs.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-test-ui\tasks\R3_TEST_UI_TASK.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-test-ui\src\image_correction\test_ui\app.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-test-ui\tests\unit\test_test_ui_core.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-test-ui\configs\evaluation\r3-test-ui.example.yaml`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-test-ui\src\image_correction\test_ui\settings.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-test-ui\src\image_correction\test_ui\page.html`
- last assistant text: Status: the UI package and its tests are green (core 131, app 42). I'm now writing the glue entry script 'scripts/r3_e2e/test_ui_serve.py', which connects the UI to the driver and the HTTP clients.
