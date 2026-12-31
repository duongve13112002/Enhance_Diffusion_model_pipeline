> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 GEN-PIPELINE attempt 3: delta review (Claude)

- **Reviewer:** Claude Code, Opus 5.5 (`claude-opus-5-5`), effort medium, QA role. I did not write this code. Gemini reviews attempts 2 and 3 in parallel.
- **Scope:** `git diff 703faeb ab09a00` (12 files). I read the attempt 3 section of `tasks/R3_GEN_PIPELINE_TASK.md`, `tasks/R3_GEN_PIPELINE_A2_REVIEW_CLAUDE.md`, and every changed source hunk. I also read the unchanged code each hunk relies on: `_terminal_for_verdict`, `_conclude`, `cancel`, `select`, `_restore_wait`, `aclose`, `CandidateVerdict.__post_init__`, `build_prompt_envelope`, `build_verified_prompt_envelope` and `_planner_identity`.
- **Verdict: PASS.**
  - A2-1 is fixed as a class.
  - The restored-pass re-check holds against stale, swapped, partial and raced records.
  - R-244 keeps a real planner identity and does not drop requirements.
  - All three P3 tests fail without their fix.
  - No P0-P2 findings. There are four non-blocking notes.

## Findings

None blocking (no P0-P2).

### Non-blocking notes (P3 or nit, no attempt cost)

- **N1 (nit):** `_recheck_restored` (`generation_pipeline.py:1815`) builds `_Facts` with `selection_status="manual"` on the deadline path too.
  - The terminal record still carries the true status (`deadline_default`, pinned by `test_the_deadline_of_a_restored_wait_applies_the_same_recheck`).
  - `_terminal_for_verdict` accepts both values, so the decision is the same.
  - Passing the real status in would make the facts honest.
- **N2 (note, same trust boundary as PM decision 3):** after a verified re-check, `_apply_restored` writes `{**wait.record, ...}`, which is the record snapshot taken at restore time. The bindings, however, were checked against `job.record`, which is re-read at the choice.
  - No in-process writer touches the record while the wait is registered: cancel and the timer both remove the wait first.
  - So a difference needs an out-of-process rewrite of the store, which is the accepted local trust boundary.
  - Not a wrong result in any reachable in-process path.
- **N3 (note):** the verdict record keeps counts, status and reasons, but not the verifier provenance or the `is_trusted_verifier` flag.
  - A restored pass therefore proves that the record is the one written from a live `CandidateVerdict`. It does not prove that the verifier was trusted.
  - This is sound only because the record is written only from `pending.result.ranked`, whose constructor (`generation_acceptance.py:404-423`) already enforced the trusted-verifier rule.
  - This is the integrity-not-origin trade the user accepted (decision 247 item 8, PM decision 3).
- **N4 (P3, possible flake):** the A2-3 assertion `time.monotonic() - started < 6` (`test_generation_pipeline_attempt2.py:108`) is a wall-clock bound.
  - The margin to the client's 10 s bound is 4 s. A heavily loaded CI runner could approach it.
  - `SlowClient.stopped_by_flag == [True]` already proves the stop by itself, so the time bound could be loosened or dropped if it ever flakes.

## Probes (scratch tree, slot limiter, reproduced)

File `test_review_a3_probes.py` in the copied allowlist tree (deleted after the run). All 4 passed:

```
PROBE race job_already_terminal completed deadline_default
PROBE double ['job_already_terminal', <GenerationJobState.NOT_COMPLETED: 'not_completed'>] not_completed 0
PROBE cancel cancelled job_already_terminal
PROBE swap needs_review verdict_record_invalid False
```

| Probe | Setup | Result |
|---|---|---|
| Choice vs timer | A choice's first `read_artifact` blocks (thread event). The selection deadline fires during it, and then the read is released. | The timer pops the wait, re-checks it and concludes `deadline_default` once. The choice gets 409 `job_already_terminal` (the identity check at `:1742`). `count_open() == 0`, `_restored` is empty. |
| Double choice | Two concurrent `select` calls (choices 1 and 0). | Exactly one terminal write (`not_completed` for choice 0); the other gets 409. No `await` lies between the identity check and the `del`. |
| Cancel during re-check | A choice blocks in its read, and `cancel` runs. | The job ends `cancelled`, and the choice gets 409. |
| Cross-job swap | Job A's verdict record bytes are placed on job B, with the artifact row digest and B's `verdict_record_sha256` made consistent. | `needs_review`, `restored_recheck=verdict_record_invalid` (the job id and request bindings). Not a pass. |

## Check of each requested item

| Item | Result | Evidence |
|---|---|---|
| A2-1 as a class | fixed | `_select_restored` re-checks while the wait is registered and its timer armed. Any non-store exception gives 503 `restored_recheck_unavailable`. Removal happens only after an identity check (`self._restored.get(...) is not wait`). The timer pops first, then re-checks under `except Exception`, which gives `failed internal_error`. Live `select` now has the same guard. `cancel` pops only before `_finalize`, which never raises. Tests: transient `OperationalError`/`PermissionError` (the retry passes), persistent error (two 503s, then `failed` at the deadline, `count_open()==0`). Probes above. |
| Restored pass only via `_terminal_for_verdict` | holds | `_apply_restored` takes `decision.state` from `_recheck_restored`, which called `_terminal_for_verdict`. No other `COMPLETED` writer appears (the AST test passes). The store still requires `pass_proof`. |
| Order of reads | sound | The candidate bytes are hashed against the ranked digest. Then the job head (state, config). Then the job-record digest (`verdict_record_sha256`). Then the verdict artifact, re-hashed by the store against its row and compared to the job-record digest. Then the document bindings: schema, job id, request digest, `config_sha256`, planner dict equality (non-empty), digest formats, exact rank order, entry key set, counts and pass allowlist. Last, `_terminal_for_verdict` checks the ledger, prompt, references, candidate digest and caps. A missing or older-build digest gives `verdict_record_missing`. Bytes changed without the row gives `verdict_record_unreadable` (store refusal). A digest named by another record gives `verdict_record_mismatch`. |
| Stale or partial record | fail closed | A record that could not be stored leaves no digest, so the wait only reviews (test). A truncated or altered file fails the store re-hash. A consistent rewrite is caught by the document bindings (19 tamper cases plus my swap probe). The only remaining forgery is a consistent rewrite of DB row, file and job record together: PM decision 3, accepted. |
| Restored counts and allowlist vs live constructor | consistent | `_restored_verdict` mirrors `CandidateVerdict.__post_init__`: count sum, `identity_matches <= identity_total`, `PASS_REASON` iff pass, and the complete-pass conditions. A live verdict therefore always round-trips (`test_a_job_is_not_given_a_pass_by_a_second_start_or_a_second_choice` reaches `completed`). `type(x) is int` rejects JSON booleans. |
| R-244 planner identity | holds | Every generation prompt is declared `NATURAL_LANGUAGE` (`generation_planning.generation_prompt_envelope`), so the planner always runs. `_planner_identity` (`generation_pipeline_runtime.py:159-165`) still raises `planner_identity_missing` without a successful attempt. The recorded planner dict holds `str()` values from that attempt, and the restored check requires a non-empty dict equal to the record. |
| R-244 requirements | none dropped by code | Admission keeps `_enforce_input_limits` (same `build_prompt_envelope` call, same id `f"{request_id}-{role}"`). Malformed JSON or XML previously gave `NEEDS_REVIEW`, not `ValueError`, so admission refusals are unchanged. A VLM that misses a requirement leaves coverage untrusted, which caps the job (`ledger_untrusted`). User-typed kinds no longer bind: PM decision 2, accepted. |
| P3 tests fail without fix | yes | Mutants below. |

## Mutants (copied allowlist tree, focused tests, `-n 2`, slot limiter)

| Mutant | Focused tests | Result |
|---|---|---|
| MA: `stop.set()` replaced by `pass` (`:1146`) | `test_generation_pipeline_attempt2.py` | killed (`1 failed, 28 passed`) |
| MB: `if seed not in stored` filter removed (`:1532`) | `test_generation_pipeline_attempt3.py` | killed (`1 failed, 37 passed`) |
| MC: demotion condition reduced to `isinstance(result, Mapping)` (`:1921`) | `test_generation_pipeline_attempt2.py` | killed (`1 failed, 28 passed`) |

I restored the source after each mutant (`cmp` with the worktree file: identical).

## Checks run

| Check | Result |
|---|---|
| Import origin | `image_correction` from scratch-tree `src`; `no_user_site=1` |
| Delta tests (attempt3, attempt2, properties, runtime, planner, automatic_config), slot limiter, `-n 2`, `--hypothesis-profile=explore` | `182 passed in 52.39s` |
| Probes (4) | `4 passed` (output above) |
| Mutants MA-MC | 3/3 killed |
| ruff, mypy | not_run: no concrete suspicion (decision 111) |

## not_run

- Full suite, CI, live, GPU and network runs: policy.
- The author's wider 710-test delta (jobs, jobs_api, wiring, retrieval, run, failures, `r3_gen_8gb_profile`, `claude_escalation`): not repeated on the same bytes (decision 111). My run covers the files that changed.
- `test_auto_reference_authority` and `test_auto_reference_use_guard`: known hang.
- An API-level test of the 503 path: author residual. The router passes `status` through. I did not probe it.

## Coverage table

| Dimension | Result |
|---|---|
| Correctness (restored decision, live guard, envelope change) | no finding; N1 nit |
| Edge and failure paths (transient or persistent errors, missing, older-build and partial records) | no finding |
| Concurrency (choice vs timer, double choice, cancel mid re-check, second `start()`) | no finding (probes) |
| Security and secrets | no secret read; unkeyed digests are PM decision 3 |
| Evidence binding (verdict record, planner, request, config, rank order) | holds; N2 and N3 notes |
| Configuration audit | no new setting; literals `VERDICT_RECORD_SCHEMA`, `_ITEM_CANDIDATE` and the 503 code are correctly protocol-bound; `AUTOMATIC_PROFILES` addition is test-only |
| Lifecycle and cleanup (timers, slots, `aclose`) | no finding; `count_open()==0` in every probe |
| Tests (P3 killers, tamper table) | real killers; N4 timing note |
| Docs (`configs/README.md`, docstrings, task file) | consistent with the code |

## Handoff

- **Current status:** review written, verdict PASS. Not staged or committed. Scratch tree removed.
- **What was already done:** delta tests under `explore`, 4 race and swap probes, mutants MA-MC.
- **What the next agent must do:** the PM merges this review with Gemini's, optionally applies N1 and N4 at integration, and records N2 and N3 under PM decision 3.
- **What must not be repeated:** the 182-test delta run, the 4 probes and the 3 mutants on these bytes.
