> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CORRECT-HTTP: generate-then-correct e2e through the real `correction-serve` HTTP service

Role `sonnet-correcthttp` (implementer, Claude Sonnet 5.5, effort high). Branch `r3-correct-http-20261012`. Requirements: R-165 (generate-then-correct is one request; correction-on e2e was `not_run`), R-003, R-175, R-216 (live pass of about 5 R3-E2E prompts after code-complete); R-008 and R-233 are touched (correction-on arm, `correct_when` untouched). No requirement narrowed.

## Task brief

- **Objective:** let `scripts/r3_e2e/run_generation_e2e.py` drive a running `correction-serve` over HTTP so correction-on runs through the real service; in-process correction-off is unchanged.
- **Research required before code:** answered in the evidence table below (route contract, auth, deliverable availability, knowledge-client conventions).
- **Configuration impact:** new client settings file (`GenerationHttpClientSettings`, every field required), new driver flag `--service-client`, new 8 GB correction-on profile and client example. Server runtime config unchanged (`config.py` untouched; the generation modules are outside the qualified scopes).

## Completion report

### Work completed

- **Server additions** (needed because the corrected bytes were not downloadable, listed as an open follow-up in `tasks/R3_GEN_CORRECT_TASK.md`):
  `GET /v1/generation/jobs/{id}/deliverable` (digest-checked against the record, codes `job_has_no_result` 409, `job_has_no_deliverable` 409, `deliverable_unavailable` 410, `deliverable_digest_mismatch` 500); `GenerationCorrector.result_bytes` + `InProcessGenerationCorrector.result_bytes`; receipt gains `request_sha256` and `config_sha256`; authenticated `GET /v1/generation/service-info` (contract `generation-jobs/1`, service id, `config_sha256`, correction mode and provider profile id).
- **HTTP adapter** `src/image_correction/generation_http_client.py`: `HttpGenerationService` implements `GenerationServiceLike` (+ `deliverable_bytes`, so `DeliverableService`), `GenerationHttpClientSettings`, `load_generation_http_client_settings`, `parse_receipt`, `parse_service_identity`. Knowledge-client conventions reused (httpx, `LoadedSecret`, `resolve_ca_bundle`/`client_verify`, retries only on transport errors and 429/502/503/504, streamed byte bounds, fixed error codes, key never in repr, client closed on every path, redirects refused, non-loopback needs https + key + `allow_remote_endpoint`).
- **Driver HTTP mode:** `--service-client PATH`. Correction-on without it fails `correction_requires_http_mode` (no in-process fallback, no silent correction-off). Start checks: service id/contract, `config_sha256` equals the local profile digest (`server_profile_mismatch`), correction mode/route equal the profile (`server_correction_mismatch`). Per case the driver downloads raw candidates and the deliverable and verifies each digest against the record before writing it. Evidence `environment.generation_service` binds mode, endpoint, server-reported identity, profile digest; per row the job ids, terminal state, timings (incl. enhancement-stage timings, decision 250b), raw candidate and corrected deliverable paths and hashes. Rows end `service_error` or `evidence_incomplete` rather than passing on missing bytes.
- **Profiles:** `configs/evaluation/r3-gen-8gb-correction.example.yaml` (copy of r3-gen-8gb with `mode: after_generation`, FLUX images-edit `provider_profile_id`, loopback `correction-serve` listener 127.0.0.1:8070) and `...-correction-client.example.yaml`.
- **Docs (once, at acceptance):** `scripts/r3_e2e/README.md`, `tasks/R3_GPU_BATCH_RUNBOOK.md` (D2, Arm C in section 7, section 8), `docs/generation-pipeline.md`, `configs/README.md`, `docs/note/R3-correct-http.md` + `docs/note/README.md`, `implementation-notes.md`.

### Result and evidence (CPU only, no GPU, no live model)

- Focused set: `test_r3_e2e_generation_http.py`, `test_r3_e2e_generation_driver.py`, `test_generation_http_client.py`, `test_generation_correction_adapter.py`, `test_generation_jobs_api.py`, `test_generation_correction_stage.py`, `test_r3_gpu_runbook_profiles.py`: **348 passed in 21.25s** (via `test_slot.py`, `-n 2`, absolute basetemp under `.tmp/r3-correct-http/`). No full suite (CI is canonical).
- New tests: `test_generation_http_client.py` (40 test functions, parametrized to 95+ cases, real routes through `httpx.ASGITransport`; doubles only for model backends/stages), `test_r3_e2e_generation_http.py` (14, driver through the real routes via `Wiring`, plus `TamperingTransport`), additions in the adapter, jobs-api and runbook-profile tests.
- Hypothesis (decision 130) in `test_generation_http_client.py`: receipt round trip, per-field junk/omission rejection, arbitrary-bytes never crash the parser (only `GenerationPipelineError`), identity parser invariants.
- Failure paths covered: auth refusal (401/403, missing key), 4xx/5xx mapping, retry bound, timeout, deadline, redirect refusal, cancel, malformed/oversized reply, missing/mismatched deliverable (409/410/500 and tampered bytes), candidate index invalid, client closed on every path.
- **Ruff check:** `All checks passed!`
- **`ruff format --check`:** `11 files already formatted`
- **mypy** (project config, `files = ["src/image_correction"]`, plus the driver script): `Success: no issues found in 266 source files`. Passing the changed test files explicitly (outside the project mypy scope, which CI does not check) reports 159 errors in 21 files, nearly all pre-existing in untouched test files; the three nits in my own new tests (`test_generation_http_client.py`, `test_generation_correction_adapter.py`, `test_r3_gpu_runbook_profiles.py`) were fixed. `test_generation_correction_stage.py` still reports 6 errors on protocol fakes (`StubCorrector` lacks `result_bytes`, `ScriptedStages` lacks `remaining_cloud_calls`); `remaining_cloud_calls` is not in my diff (pre-existing), `result_bytes` was caused by the new Protocol method. The runtime check is structural, so tests pass; the fix is a one-line stub method in a file I did not otherwise touch (not done, see next-agent items).
- LF check: no CR left in any touched file.

### Targeted mutants (decision 110; scratch copy `.tmp/r3-correct-http/mut`, focused tests only, then deleted)

| # | Mutant | Result |
|---|---|---|
| M1 | drop 503 from retryable statuses | KILLED (`test_a_transient_status_is_retried_within_the_bound_then_succeeds[503]`) |
| M2 | loopback keyless rule off | KILLED (`test_an_unsafe_or_incomplete_client_configuration_is_refused`) |
| M3 | server-side deliverable digest check inverted (client) | KILLED (`test_a_corrected_deliverable_is_downloaded_and_its_digest_is_the_records`) |
| M4 | driver profile digest compare inverted | KILLED (`test_http_mode_runs_through_the_real_routes_and_binds_the_evidence`) |
| M5 | driver `correction_requires_http_mode` guard off | KILLED (`test_correction_on_without_a_service_client_is_refused_not_turned_off`) |
| M6 | driver candidate digest check inverted | KILLED (same evidence test) |
| M7 | driver deliverable digest check off | first run SURVIVED (the server digest check shadowed it); added `test_bytes_the_record_does_not_name_are_never_written_as_evidence` with `TamperingTransport`; re-run KILLED |
| M8 | correction mode compare inverted | KILLED |
| M9 | `result_bytes` digest match inverted | KILLED (`test_result_bytes_serves_the_artifact_the_record_names_by_digest`) |
| M10 | deliverable media-type check inverted | KILLED |

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Generation job routes, receipt shape, errors | `src/image_correction/generation_jobs_api.py` (this branch base `4965b2a3`) | raw | POST/GET/cancel/select/candidates; receipt had no actor/request/config digests; errors `{"error", "detail"?}` | source-verified |
| Auth model of the correction listener | `correction_production.serve_correction_jobs`, `correction_jobs_api.correction_request_authorizer` | raw | `Authorization: Bearer`; loopback dev listener uses `development_actor_id`; only `/health/live` public; server never echoes actor id | source-verified |
| Were corrected bytes downloadable? | `generation_jobs_api.py`, `correction_jobs_api.py`, `tasks/R3_GEN_CORRECT_TASK.md:9,159` | raw | No: only generation candidates; listed as open follow-up | source-verified |
| Record `deliverable` semantics | `generation_pipeline.py`, `generation_correction.py` | raw | key present only with correction configured and job passed; correction job id `<gen id>-correction`; store `read_artifact` is hash-verified | source-verified |
| Server config digest | `reviewed_authorizations.runtime_config_sha256`, `correction_settings_from_runtime` | raw | `config_sha256` equals the digest of the resolved profile, so the driver can bind to it | source-verified |
| Client conventions to reuse | `auto_reference_client.py`, `config.py` `CorrectionReferenceKnowledgeSettings`, `outbound_tls`, `project_service_secret_loader` | raw | retry set, byte bounds, key-file rules, CA bundle rules as listed above | source-verified |
| Non-loopback transport rule | decision 265 (`tasks/DECISIONS_INDEX.md`), CLAUDE.md section 8 | summary | HTTPS + receiver-checked key off loopback; SSH tunnel to loopback counts | documented |
| httpx behaviours used (ASGITransport, streaming, `follow_redirects`, timeouts) | installed httpx in canonical `.venv` | experiment (tests) | exercised by the 348-test run | experiment |
| Qualified-scope hashing constraint | `cli.py`, `correction_service` hash scopes, `generation_entry.py` docstring | raw | correction service/CLI are inside qualified implementation hashes, so all new server code is in `generation_*` modules | source-verified |
| 8 GB residency sequence SAM 3 + VLM + FLUX | none run | none | load-on-demand, GPU lease, one heavy model at a time is the design intent; never measured here | **assumption** |
| `correction-serve --project-root . --config <profile>` start command, health `/health/live` | `cli.py:479`, `correction_production.py` | raw | command exists; actual start with this profile and models not run | source-verified (command) / assumption (it fits 8 GB) |

### Design

- One adapter, one client per run: `start()` fetches service-info and verifies contract/service id before the first submit (`service_contract_mismatch`, `service_identity_mismatch`); `aclose()` closes in `finally`; double start/use-before-start are coded errors.
- Identity is the server's own report, never the client's belief; the driver then compares it with the local profile digest and correction route. A wrong profile fails closed before any job.
- Bytes are verified twice: server checks the artifact digest against the record (500 on mismatch), the client/driver checks again against the record before writing evidence (M7).
- Claude escalation ledger belongs to the server, so HTTP-mode evidence reports `{"status": "not_configured"}` for the driver counter; the PM reads the server ledger.
- No change to in-process mode: existing driver tests pass unchanged.

### Configuration audit

| Operational value or behavior | Config path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Service contract / expected service id | client file `contract`, `expected_service_id` | exact match against service-info | client example | `service_contract_mismatch`, `service_identity_mismatch` tests | configurable (contract string itself: protocol-bound `generation-jobs/1`) |
| Endpoint | `base_url`, `allow_remote_endpoint`, `tls_ca_bundle_file` | `validate_knowledge_client_url`-style: https + key off loopback; CA bundle direct project path | client example (loopback) | unsafe/incomplete configuration parametrized refusal test | configurable |
| Credential | `api_key_file` | direct `.secrets` child; bearer token charset | client example (null, loopback dev mode) | missing key / bad token / repr-leak tests (dummy keys only) | configurable |
| Timeouts | `connect_timeout_seconds`, `read_timeout_seconds`, `request_deadline_seconds` | positive floats, deadline >= timeouts | client example | timeout and deadline tests with non-default values | configurable |
| Retries | `max_attempts`, `retry_backoff_seconds` | bounded ints/floats | client example | retry-bound and exhaustion tests | configurable |
| Reply size bounds | `max_receipt_bytes`, `max_image_bytes` | positive ints | client example | oversize receipt and image tests | configurable |
| Retryable status set {429,502,503,504} | none | n/a | n/a | M1 | protocol-bound |
| Job id pattern `gen-<24 hex>`, error-code pattern, bearer charset, image media types, receipt/identity key sets, terminal states | none | n/a | n/a | parser/property tests | protocol-bound |
| Small-body bound 65 536 B (service-info, error bodies) | none | n/a | n/a | oversize error-body test | protocol-bound (parser limit) |
| Route paths `/v1/generation/...` | none | n/a | n/a | real-route tests | protocol-bound |
| Driver `ACTOR_ID = "r3-e2e-driver"` | existing | n/a | n/a | existing driver tests | test-only/evaluation label (pre-existing, unchanged) |
| Correction on/route for the server | `generation_pipeline.correction.mode`, `provider_profile_id` | existing schema | correction example | profile-C load test, `server_correction_mismatch` test | configurable |
| Driver mode | CLI `--service-client` | file validated by loader; correction-on refuses without it | README/runbook | `correction_requires_http_mode` test | configurable |
| Listener host/port, models, devices, VRAM, steps, seed, geometry of FLUX/SAM/VLM | existing server profile fields (unchanged) | existing | correction example | existing profile tests; profile-C test | configurable (unchanged) |

No literal classified `defect`.

### Problems, risks and remaining work

- Profile example is a full copy of r3-gen-8gb because there is no `extends` mechanism; drift is caught only by the profile-C test (`raw_c == raw_e` after flips).
- The 8 GB residency sequence and the `correction-serve` start with the correction example are unverified assumptions (labelled in the profile header, runbook and note).
- `LESSONS_LEARNED.md` is at its character budget; I did not edit it (candidates below).

### `not_run`

- Live GPU run, Arm C of the runbook, residency/VRAM measurement, real model loads.
- TLS / non-loopback endpoint against a real server (only validation and loopback tested).
- Windows and Ubuntu CI (PM runs; Ubuntu CI of the push is canonical).
- Full test suite (policy).
- Gemini/cloud paths; Claude ledger from the server in HTTP mode.

### Lesson candidates for the PM (not written to LESSONS_LEARNED)

1. The Edit tool writes CRLF in this worktree; run `sed -i 's/\r$//'` before `ruff format --check` or commit.
2. In bash heredocs, `\\` escapes collapse; build backslash literals with `chr(92)` or use the Write tool.
3. `Path.write_text` on Windows translates `\n` to `\r\n`; use `write_bytes` for anything hashed.

### Commit note

The brief asks for commits on the branch while the footer says the PM commits; I followed the brief and committed once on the branch (not pushed). The PM may squash or re-commit.

## Handoff

- **Current status:** implementation, tests, docs and mutants complete on branch `r3-correct-http-20261012`; checks green as quoted above; committed on the branch, nothing pushed.
- **What was already done:** everything under "Work completed"; scratch under `.tmp/r3-correct-http/` removed.
- **What the next agent must do:** (1) PM: integrate, run Ubuntu CI; (2) add a `result_bytes` stub to `StubCorrector` and `remaining_cloud_calls` to `ScriptedStages` in `tests/unit/test_generation_correction_stage.py` if the project wants tests mypy-clean; (3) run the live Arm C of the runbook (D2) on the 8 GB machine and record the residency sequence outcome; read the server Claude ledger; (4) consider a profile `extends` mechanism to avoid the copied example.
- **What must not be repeated:** research on route/auth/deliverable (see table); re-running the mutants unless the changed lines move; re-deriving why corrected bytes needed a deliverable route; running the full suite in a worktree.

## Attempt 2 (review findings F1-F8 + Gemini F-02)

**Invariant (fail-closed, decision 130).** In HTTP mode a case may end and the next start only after a *proven* outcome: a terminal job whose paid-call record was read, or a refusal the service proved (4xx other than 408, the service's own `error` code, no earlier attempt of unknown outcome). Any step whose outcome cannot be proven (submit timeout/transport/5xx/unparsed 4xx/exhausted retries, omitted record, unanswered poll or cancel) stops the run with `service_error` or `cloud_call_record_unreadable`; later cases are `skipped_after_abort`. Bug class: "unproven step treated as proven".

| Finding | Root cause | Class sweep | Change | Test |
|---|---|---|---|---|
| F1 P2 omitted record = 0 Gemini calls | `gemini_successes` read a `record_omitted` marker as "no calls" | `_candidates` already made `record_omitted` `evidence_incomplete`; Claude counts live in the same record | `gemini_successes` raises `cloud_call_record_unreadable` on the marker | `test_gemini_successes_counts_response_ids_only` (unit), `test_an_omitted_record_...stops_the_run` (route) |
| F2 P2 unknown submit = `submit_refused` | driver mapped every submit `GenerationPipelineError` to a refusal | poll/cancel already `service_error`; download errors follow a terminal job with a known count (correct); malformed receipt covered | new `GenerationRefusedError`, raised by the client only when proven; driver HTTP mode: any other submit error -> `service_error` row (+`idempotency_key`) and abort | `test_a_submit_with_an_unknown_outcome_stops_the_run` (7), `test_only_a_proven_refusal_lets_the_next_case_start`; client: `..._proven_refusal` (9), `..._after_an_attempt_of_unknown_outcome...` (4), `test_exhausted_retries_are_never_a_refusal`, Hypothesis `test_property_a_call_is_a_refusal_only_when_proven` |
| F3 P3 untested `evidence_incomplete` | declared deliverable without digest had no explicit error or test | - | explicit `deliverable_digest_missing` | `..._is_never_written[...digest_missing]` (null and non-string) |
| F4 P3 deliverable not bound to candidate | no check against selected candidate | all deliverable kinds | `_deliverable_binding_error`: index, source, not-corrected, unknown kind; generation kind must equal raw; selected-but-unverified -> `selected_candidate_unverified` | `..._is_never_written` (7), `test_a_generation_deliverable_must_be_the_selected_candidate_itself`, `test_a_selected_candidate_that_was_never_verified_...` |
| F5 P3 error body unbounded in time | `_error_code` used `math.inf` | other body reads already carry the deadline | `_error_code` takes the exchange deadline | `test_a_slow_error_body_is_bounded_by_the_request_deadline` |
| F6 P3 docstring vs code | generation branch of `deliverable_bytes` did not compare | correction branch already compares | digest check added (`deliverable_digest_mismatch`, 500) | `test_a_generation_deliverable_is_checked_against_the_recorded_digest` |
| F7 P3 | `StubCorrector` lacked `result_bytes` | other stubs have it | added (raises `NotImplementedError`) | used by the F6 test |
| F8 P3 "Nothing is retried" | false in HTTP mode | README had the same line | driver docstring and README reworded | docs only |
| Gemini F-02 P3 negative Content-Length | `int()` accepted `-1`, bypassing the bound | all `_read_bounded` callers | negative -> `generation_reply_length_invalid` | `test_a_negative_content_length_is_refused_as_an_invalid_length` |

**Checks (once, final bytes).**
- Focused set (http, driver, client, adapter, jobs_api, correction_stage, gpu_runbook_profiles): `384 passed`.
- `ruff check`: `All checks passed!`; `ruff format --check`: `7 files already formatted`; mypy (`src/image_correction` + driver, `MYPYPATH=src`): `Success: no issues found in 266 source files`.
- Mutants (in place, restored byte-identical, 9/9 KILLED): M1 drop `record_omitted` check; M2 submit always `submit_refused`; M3 refusal ignores unknown outcome; M4 408 as refusal; M5 drop `candidate_index` binding; M6 drop negative-length check; M7 error body read with an infinite deadline; M8 drop generation digest compare; M9 5xx not an unknown outcome.
- `not_run`: full suite (Ubuntu CI is canonical); GPU and live models; Windows CI. The old `evidence_incomplete` status clause is kept (now mostly shadowed by the explicit errors); no mutant on it.
- Configuration audit: no new knobs; new literals are fixed error codes and status sets (`protocol-bound`); attempt-1 rows unchanged.

**Current status:** attempt 2 implemented and checked; uncommitted, nothing staged.
**What was already done:** F1-F8 and Gemini F-02 fixed with tests; class sweep above; README line fixed.
**What the next agent must do:** review the delta only (each listed finding, no regression); PM commits and updates docs, notes and lessons once at acceptance (candidate lesson: an unproven step stops the run, it is never recorded as a refusal).
**What must not be repeated:** the full suite in a worktree; re-running the nine mutants unless the changed lines move; re-researching route/auth/deliverable (attempt-1 table).
