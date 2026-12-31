> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CORRECT-HTTP attempt 2: delta re-review (Claude)

Reviewer `opus-correcthttp-rerev` (`opus-qa-high`, Claude Opus 5.5, effort high). Scope: `git diff c431fe4d 69ac0b49` only (decision 112 step 4). Worktree detached at `69ac0b49`; nothing tracked was edited. Inputs: round-1 review `tasks/R3_CORRECT_HTTP_REVIEW_CLAUDE.md`, the Gemini review (`.tmp/agy-work/correcthttp-review-g/out/review.md`), the attempt-2 section of `tasks/R3_CORRECT_HTTP_TASK.md`.

**Verdict: ACCEPT.** Every listed finding is fixed. The fail-closed invariant holds across all 15 sibling probes (the `null` ledger case is R-2). No P0-P2 regression in the changed lines. Two nonblocking items remain (R-1 process, R-2 P3 residual in unchanged code).

## Findings: fixed or not

| Finding | Fixed? | Evidence |
|---|---|---|
| F1 P2: an omitted record charged zero calls | **fixed** | Round-1 reproduction rerun (probe `ledger-omitted`): `abort=cloud_call_record_unreadable`, case `evidence_incomplete`, `calls.json` `call_record=cloud_call_record_unreadable`, next case `skipped_after_abort`. Was: `abort None`, next case ran. |
| F2 P2: an unknown submit outcome did not stop the run | **fixed** | Round-1 reproduction rerun (probe `F2_submit_timeout`, all 3 attempts time out): `service_error`, `reason generation_timeout`, `abort=service_error`, next case `skipped_after_abort`, `idempotency_key` recorded, client closed. Was: `submit_refused`, `abort None`. |
| F3 P3: untested `evidence_incomplete` clause | fixed | Explicit `deliverable_digest_missing` plus tests (null and non-string digest). The old clause is kept and is now shadowed, as the task file states. |
| F4 P3: deliverable not bound to the selected candidate | fixed | `_deliverable_binding_error` (`run_generation_e2e.py:694-710`) checks index, source, not-corrected and unknown kind. A generation kind must equal the raw digest. Reviewer mutant RM2 (accept a correction equal to raw): see below. |
| F5 P3: error body read without a deadline | fixed | `_error_code` takes the exchange deadline (`generation_http_client.py:707-719`). A late body gives `None`, which is an unknown outcome and not a refusal (test with a fake clock). |
| F6 P3: docstring overstated the server check | fixed | Generation branch of `deliverable_bytes` now compares the digest (`generation_pipeline.py:1569-1572`); test added. |
| F7 P3: `StubCorrector` lacked `result_bytes` | fixed | Stub added; labelled test-owned. |
| F8 P3: "Nothing is retried" | fixed | Driver docstring and README reworded; both match `_RETRYABLE_STATUSES` (`{429, 502, 503, 504}`) and the transport-error retry. |
| Gemini F-02 P3: negative Content-Length | fixed | `length < 0` gives `generation_reply_length_invalid` (`generation_http_client.py:693-694`); test added. |

## Fail-closed invariant: sibling probes

Probe `.tmp/rerev/scratch/tests/unit/test_rerev_probe.py` (deleted after the run). It drives the real driver, the real `HttpGenerationService` and the real routes over `httpx.ASGITransport`. A labelled transport double misbehaves only for the first of two cases.

| Sibling | First case | Run | Expected |
|---|---|---|---|
| submit 408 + service code | `service_error` (`request_timeout`) | aborted | yes |
| submit 429 on every attempt | `service_error` (`generation_http_429`) | aborted | yes (exhausted retries are never a refusal) |
| submit 429, then 409 + code | `submit_refused` (`queue_full`) | next case `completed` | yes: 429 is raised before `create_job` (`generation_pipeline.py:1401-1402`), so it proves no admission |
| submit 400, empty body | `service_error` (`generation_http_400`) | aborted | yes |
| submit 503, then 409 + code | `service_error` (`queue_full`) | aborted | yes |
| submit timeout, then 409 + code | `service_error` (`queue_full`) | aborted | yes |
| submit 307 | `service_error` (`generation_redirect_refused`) | aborted | yes |
| submit 202, wrong media type | `service_error` (`generation_media_type_mismatch`) | aborted | yes |
| poll 500 | `service_error` (`boom`) | aborted | yes |
| poll 404 + code (a proven refusal on poll) | `service_error` | aborted | yes: only a *submit* refusal continues |
| candidate download 503 | `evidence_incomplete` | next case runs | yes: the job is terminal and its paid-call record was read, so the outcome is proven; the download is a side-effect-free GET |
| deliverable download 500 | `evidence_incomplete` (`boom`) | next case runs | yes (same reason) |
| record omitted (`record_omitted`) | `evidence_incomplete`, `cloud_call_record_unreadable` | aborted | yes |
| ledger not a list | `cloud_call_record_unreadable` | aborted | yes |
| ledger `null` | `completed`, `readable`, 0 calls | next case runs | see R-2 |

**Server cross-check (code inspection).** A refusal is only a proof if the server never answers 4xx after it admits a job. In `GenerationPipelineService.submit` (`generation_pipeline.py:1380-1429`), every 4xx (`identifier_invalid`, the 409 conflict, the 429 `generation_queue_full`, the budget check) is raised before or inside `create_job`. After admission, `_store_request` swallows its own errors (`:1674`). An oversized receipt is a 500 (5xx, so unknown). The client's rule therefore matches this server.

## Regression and mutants

Every run used the canonical `.venv` through `test_slot.py`, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` set to `src`, `-n 2 -p no:cacheprovider`, basetemp, `TEMP` and `TMP` under `.tmp/rerev/`, and the `ANTHROPIC_*` variables unset. Import origin was asserted: worktree `src/image_correction/__init__.py` for the regression set, scratch `src` for the probes and mutants.

- **Regression set:** the 44 `test_*.py` modules under `tests/` that `rg -l` finds for `generation_http_client|generation_pipeline|run_generation_e2e`: **2976 passed, 1 skipped** (Windows symlink privilege) in 467.53 s.
- **Reviewer mutants** (scratch copy; the 4 focused files: client, driver, driver-http, correction-stage):

  | Mutant | Change | Result |
  |---|---|---|
  | RM1 | drop the `DeliverableService` guard, so in-process submit errors also abort | **killed** (`test_submit_refusal_is_recorded_and_the_run_continues`) |
  | RM2 | accept a correction deliverable equal to the raw candidate | **killed** (`..._is_never_written[_same_as_raw-deliverable_not_corrected]`) |
  | RM3 | a 5xx with a service code counts as a proven refusal (`< 600`) | **killed** (`test_only_a_4xx_..._proven_refusal[500-body7-False]`) |

## Nonblocking items

- **R-1 (process, for the PM):** the attempt-2 task file says its 9 mutants ran "in place, restored byte-identical" (`tasks/R3_CORRECT_HTTP_TASK.md:143`). Footer rule 5 requires a scratch copy. The tracked bytes reviewed here are unaffected; the PM decides whether this counts as a handoff-rule breach.
- **R-2 (P3, unchanged code, residual):** `gemini_successes` reads `cloud_generation: null` as zero calls (`run_generation_e2e.py:394-396`, attempt-1 code). The server only ever omits the key or writes a list (`setdefault`, `generation_pipeline.py:1046`), so only a buggy or lying server can send `null`. The fail-closed form would be `if "cloud_generation" not in record: return 0, 0` and refuse `None`. Not P0/P1, so it does not fail the attempt.
- Nit, not a finding: `declared.get("candidate_index") != selected` accepts `True` for index 1 (Python `True == 1`). Harmless, because the digest binding still applies.

## not_run

| Check | Reason |
|---|---|
| Ruff, mypy | Author-reported clean; no concrete suspicion (decision 111). |
| Implementer mutants M1-M9 | Not replayed; the reviewer adds at most 3 (decision 110). |
| Explore-profile Hypothesis | The new property test is in the regression set (`ci` profile); no parser change beyond it. |
| Full suite, Windows CI, live/GPU/TLS | Policy and scope. |

## Handoff

- **Current status:** re-review complete; verdict ACCEPT.
- **What was already done:** F1/F2 reproductions rerun; 15 sibling probes; regression set; 3 reviewer mutants. Scratch `.tmp/rerev/` deleted.
- **What the next agent must do:** PM: integrate attempt 2; rule on R-1; optionally queue R-2 as a one-line follow-up; docs, notes and lessons once at acceptance.
- **What must not be repeated:** the sibling probes and the server pre-admission check; the round-1 auth, ownership and digest analysis.
