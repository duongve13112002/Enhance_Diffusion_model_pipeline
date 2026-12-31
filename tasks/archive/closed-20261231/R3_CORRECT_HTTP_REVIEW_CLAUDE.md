> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CORRECT-HTTP attempt 1: independent review (Claude)

Reviewer `opus-correcthttp-rev` (`opus-qa-high`, Claude Opus 5.5, effort high). Scope: `git diff 4965b2a3 c431fe4d`, single pass (decision 112). Worktree detached at `c431fe4d`; nothing tracked was edited. Requirements: R-165, R-003, R-175, R-216; CLAUDE.md sections 5, 6, 8; decisions 250b, 265.

**Verdict: RETURN.** Two P2 findings, both from one bug class: HTTP-mode paths whose outcome is unknown fail open in the driver's run-level accounting. Auth, ownership, digest binding and lifecycle are sound.

## Findings

### F1 (P2, reproduced): a server-truncated record charges zero Gemini calls, and the run continues

- **Where:** `scripts/r3_e2e/run_generation_e2e.py:728`, together with `gemini_successes` at `:385`.
- **Bug class:** fail-open accounting on a server-truncated document.
- **Mechanism:** when a receipt would exceed `max_response_bytes`, the route replaces the whole record with `{"record_omitted": "response_limit"}` (`generation_jobs_api.py:188`; the correction profile sets this limit to 1 MiB at line 106). `_write_candidates` detects that marker. `gemini_successes` does not: `record.get("cloud_generation")` is `None`, so it returns `(0, 0)` with `call_record: "readable"`.
- **Probe:** `.tmp/rev/probe_driver.py` P1. It drives `_run_case` with a labelled `DeliverableService` double whose terminal record is the marker.
- **Observed:** `status evidence_incomplete, gemini 0, abort None`, so the next case starts.
- **Expected:** the paid-call record is unreadable, so the run stops. The module rule says "a paid budget never rests on a guess".
- **Impact:**
  - A cloud-allowed case's Gemini calls go uncounted, so the plan's `gemini_success_budget` can be exceeded.
  - `calls.json` falsely says `readable`.
  - In-process mode is not affected (no marker exists there).
- **Minimal fix:** in `gemini_successes`, raise `E2EError("cloud_call_record_unreadable")` when the record contains `record_omitted`. The existing abort path then applies. Add a tracked test.
- **Siblings probed:**
  - `_write_candidates`: handles the marker.
  - The `evidence_incomplete` rule: covered through `files["error"]`.
  - `timing_document`: only yields null timings (P3, evidence-only).
  - Per-job Claude counts, which live in the record: same root cause, fixed by the same abort.

### F2 (P2, reproduced): a submit with an unknown outcome does not stop the run

- **Where:** `scripts/r3_e2e/run_generation_e2e.py:706-710`.
- **Bug class:** same as F1 (an unknown-state HTTP path that does not abort).
- **Mechanism:** in HTTP mode, a submit can end in `generation_timeout`, `generation_transport_failed` or `generation_http_5xx` after the bounded retries. The reply may have been lost after the server admitted the job. The driver records `submit_refused` and goes on to the next case.
- **Probe:** `.tmp/rev/probe_driver.py` P2.
- **Observed:** `status submit_refused, reason generation_timeout, abort None`.
- **Expected:** `service_error` with the run stopped. That is what the new poll/cancel handler does at `:715-725` ("The job may still run, so no further case starts"), and what `scripts/r3_e2e/README.md` promises ("a service that cannot be reached after the bounded retries ends it `service_error` and stops the run").
- **Impact:**
  - An orphan server job can hold the GPU slot while the next case runs, which breaks the driver's no-overlap rule (`job_not_terminal_after_cancel`).
  - The orphan's Gemini calls are never counted.
  - The docs contradict the code.
- **Minimal fix:** for a `DeliverableService` (HTTP mode), a submit error with status >= 500 or a transport/timeout code sets `totals.abort_code = "service_error"`. A 4xx refusal can stay `submit_refused`. Add a tracked test.
- **Siblings probed:**
  - Poll and cancel: abort correctly.
  - Candidate and deliverable download failures: the job is already terminal, so `evidence_incomplete` is correct.
  - A failed `service-info` at start: setup error, exit 2, correct.

### F3 (P3, reproduced): one `evidence_incomplete` clause has no test

- **Where:** `run_generation_e2e.py:744`.
- **Probe:** reviewer mutant R2 deleted the clause `record.deliverable is not None and deliverable_file is None`. It **survived** (299 focused tests pass).
- **What the clause guards:** a declared deliverable whose `sha256` is not a string, which `_write_deliverable` returns with no error.
- **Fix:** add a driver test with `deliverable: {"kind": "correction", "sha256": null, ...}` that expects `evidence_incomplete`.

### F4 (P3, reasoned): the driver does not cross-check the deliverable against the selected candidate

- **Where:** `run_generation_e2e.py:641` onwards.
- **Gap:** for a correction deliverable, nothing checks that:
  - `deliverable.candidate_index` equals `result.selected_index`;
  - `deliverable.source_sha256` equals `raw_candidate_sha256`;
  - `sha256` differs from the raw digest.
- **Effect:** only a buggy or lying server could make `terminal.json` pair a raw hash with a correction of another candidate, or label raw bytes as corrected. The server builds the record (`generation_pipeline.py:2948-2966`), so this is defence in depth.
- **Fix:** add the three equality checks, ending in `evidence_incomplete`.

### F5 (P3, reasoned): an error body is read without the request deadline

- **Where:** `generation_http_client.py:691`. `_error_code` passes `math.inf` as the deadline.
- **Effect:** a server that sends its 64 KiB error body slowly can hold one call for up to about 65 536 x `read_timeout_seconds`, beyond `request_deadline_seconds`. A size bound exists; no total-time bound does.
- **Fix:** pass the exchange's `deadline` and monotonic clock.

### F6 (P3, reasoned): `deliverable_bytes` docstring overstates the server check

- **Where:** `generation_pipeline.py:1568`.
- **Gap:** the `generation` branch returns `candidate_bytes` without comparing against `deliverable.sha256`, although the docstring says "the record's digest is the only authority".
- **Why it is safe:** the store re-hashes the artifact, and the driver compares against the record (`_write_deliverable`).
- **Fix:** compare there too, or reword the docstring.

### F7 (P3, known): `StubCorrector` lacks `result_bytes`

- **Where:** `tests/unit/test_generation_correction_stage.py`.
- **Effect:** a mypy error in a test file outside the project mypy scope; tests pass. One-line stub.

### F8 (P3, doc): the driver docstring contradicts the client's submit retry

- **Where:** `run_generation_e2e.py:15` says "Nothing is retried … one submission".
- **What happens:** in HTTP mode the client re-sends the submit with the same `Idempotency-Key` on transport errors and 429/5xx. The server deduplicates, so no paid call repeats, but the sentence is literally false.
- **Fix:** reword it.

## Coverage table

| Dimension | Result | Evidence |
|---|---|---|
| **Auth: new routes** | clean | <ul><li>Both routes go through the same `handled` → `_authorize` path as the existing routes (`generation_jobs_api.py:234-249`).</li><li>The listener has one authorizer; there are no per-route scopes on this listener (`correction_jobs_api.py:1284`).</li><li>401 without credentials: tested (`test_generation_jobs_api` diff).</li><li>Wrong key gives 401 and is not retried (`test_a_wrong_key_is_refused…`).</li></ul> |
| **Auth: job ownership** | clean | <ul><li>`deliverable_bytes` calls `self.get(actor_id, …)`: a foreign job gets 404 and reveals nothing.</li><li>The test `test_a_foreign_unknown_or_malformed_job_id_is_a_404` covers the deliverable route with another actor.</li><li>Reviewer mutant R1 (ownership bypass) was **killed** by it and by `test_a_deliverable_before_the_result_exists_or_for_a_stranger_is_refused`.</li></ul> |
| **service-info leak** | clean | <ul><li>Fields: contract, service_id, config_sha256, correction mode, provider_profile_id.</li><li>No paths and no secrets (`generation_entry.py:67-83`).</li><li>Authenticated.</li></ul> |
| **Client key handling** | clean | <ul><li>Key only in the `Authorization` header.</li><li>`__repr__` is redacted.</li><li>Error codes are fixed and never contain body text.</li><li>Non-loopback needs HTTPS, `allow_remote_endpoint` and a key (`config.py:5511-5514`, `generation_http_client.py:168-170`).</li><li>A hostname is never treated as loopback.</li><li>No redirects followed; `trust_env=False`.</li></ul> |
| **Evidence binding: digests** | clean (P3 F4, F6) | <ul><li>Raw candidates are compared with `record.generation.candidates[].sha256` before writing; a missing digest counts as a mismatch.</li><li>The deliverable is compared with `record.deliverable.sha256` before writing.</li><li>The server re-hashes too (`generation_pipeline.py:1582`).</li><li>Receipt `request_sha256` and `config_sha256` are the job row's own values (`_receipt`).</li><li>The server `config_sha256` uses the same canonical JSON as `runtime_config_sha256` (verified: `correction_runtime.py:1999` vs `reviewed_authorizations.py:2425,2632`).</li></ul> |
| **Lying server** | clean | <ul><li>Mismatched hash, truncated or oversized body, wrong media type, content encoding, redirect, malformed or duplicate-key JSON, and a receipt for the wrong job id are all refused.</li><li>Reviewer mutant R3 (dropping the job-id check in `get`) was **killed**.</li><li>`TamperingTransport` test exists (M7).</li></ul> |
| **Fail-closed: mode** | clean | <ul><li>Correction on without HTTP mode gives `correction_requires_http_mode` (`run_generation_e2e.py:1223`).</li><li>HTTP mode has no in-process branch.</li><li>`server_profile_mismatch` and `server_correction_mismatch` are checked before any job.</li></ul> |
| **Fail-closed: unknown state** | **P2** | F1 and F2. |
| **Bounds, cancel, lifecycle** | clean (P3 F5) | <ul><li>Retries and backoff are bounded by `request_deadline_seconds` (validator line 181).</li><li>Poll, job deadline and grace come from the plan.</li><li>`start()` closes on failure; `_start_http_service` closes on failure; `_run_http` closes in `finally`.</li></ul> |
| **Regressions** | clean | Every test importing `generation_jobs_api`, `generation_pipeline`, `generation_correction`, `generation_http_client`, `generation_entry` or the driver (47 files): **2953 passed, 1 skipped** (Windows symlink privilege) in 480 s. |
| **Configuration audit** | clean | <ul><li>Every client field is required (`require_explicit_profile`), validated and present in the client example.</li><li>Non-default remote HTTPS override test exists.</li><li>No hidden material defaults.</li><li>The profile tests (`test_r3_gpu_runbook_profiles`, `test_r3_gen_8gb_profile`) passed in the run above.</li><li>The 8 GB residency assumption is labelled in the task, note, runbook and profile header.</li><li>Literal classes are acceptable.</li></ul> |
| **Docs** | P2 drift (F2), P3 (F8) | <ul><li>The README's "stops the run" claim is false for the submit path.</li><li>Otherwise the docs match the code.</li></ul> |
| **Property tests** | clean | `-k property --hypothesis-profile=explore`: 5 passed. |
| **Scope lists** | n/a | `test_evidence_hash_scopes.py` and the scope sources are unchanged in the diff, so not run. |

## Checks run

All runs used the canonical `.venv`, through `test_slot.py`, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` set to the worktree `src`, `-n 2 -p no:cacheprovider`, basetemp, `TEMP` and `TMP` under `.tmp/rev/`, and the `ANTHROPIC_*` variables unset. Import origin: worktree `src/image_correction/__init__.py`.

1. **Regression set:** the 47 files found by `rg -l` in `tests/unit`: 2953 passed, 1 skipped.
2. **Probes:** `.tmp/rev/probe_driver.py` (labelled doubles, no network) reproduced F1 and F2.
3. **Mutants:** run on a scratch copy of `src tests prompts configs contracts scripts tasks` under `.tmp/rev/mut`, using the 5 focused files:

   | Mutant | Change | Result |
   |---|---|---|
   | R1 | ownership bypass in `deliverable_bytes` | killed |
   | R2 | drop the `evidence_incomplete` clause | **survived** (F3) |
   | R3 | `get` stops checking the job id | killed |

4. **Explore-profile property run:** 5 passed.

## not_run

| Check | Reason |
|---|---|
| Ruff and mypy | Author-reported clean; a reviewer reruns only on concrete suspicion (decision 111). |
| `test_evidence_hash_scopes.py` | Scope lists unchanged. |
| Live, TLS, non-loopback and GPU runs | Out of scope and not allowed. |
| Full suite | Policy. |
| Mutants M1-M10 | Not replayed: their target lines are unchanged. |

## Handoff

- **Current status:** review complete; verdict RETURN with F1 and F2 (P2).
- **What was already done:** the full single-pass review; the regression set; the probes; 3 mutants. Scratch `.tmp/rev/` was deleted.
- **What the next agent must do:** fix F1 and F2 as one class: in HTTP mode, any path that leaves the paid-call record or the job's existence unknown stops the run. Add tracked tests for F1, F2 and F3. Optionally fix F4-F8.
- **What must not be repeated:** the auth and ownership analysis; the digest-equivalence check; the regression set, unless the changed lines move.
