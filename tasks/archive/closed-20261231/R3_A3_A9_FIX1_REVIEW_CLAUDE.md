> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 attempt 9 fix round 1: Claude delta re-review (round 2 of the attempt-9 chain)

This is an agent review under user delegation (Claude Opus 5.5), not a human review. It is the high-risk second reviewer under decision 176c. I did not write the change.

- **Scope:** commit `bc13096`, delta `c352df7..bc13096`, worktree `r3-a3`, branch `r3-a3-20261007`.
- **Rules:** CLAUDE.md section 13, decision 112 point 5 (delta only), and the bug-class discipline.
- **Changes:** this report is the only file added. No tracked file was changed, nothing was committed or pushed, and I did not coordinate with the parallel Sol reviewer.

## Verdict: PASS

All four merged items are fixed. The class sibling schedules pass on the candidate, and the round-1 probes fail on the `91f1b88` base, so they detect the old defects. The changed lines show no regression. Off-mode identity digests change only where intended (the WP8 planning identity, N3), and no evidence hash scope definition changed. The review found no P0, P1 or P2 issue in unchanged code. The notes below are non-blocking.

## Per-item disposition

| # | Item | Disposition | Evidence |
|---|---|---|---|
| 1 | A9-C1 + N3: retry fields are omitted only in identity and planning digests; dumps, the profile payload and the B3 launcher round trip stay complete; the off golden is unchanged | **Fixed** | The general JSON serializer was removed. `correction_store_identity_payload` and `runtime_settings_identity_payload` now feed all six digest consumers. Checks:<br>- My probe `test_off_profile_payload_round_trips_and_keeps_retry_fields` passes on the candidate and fails on the base.<br>- The tracked `test_b3_cluster_smoke.py` (dry run), `test_missing_object_placement.py` (including the 9-profile loader round trip, which also failed on the base in round 1) and `test_auto_reference_off_golden.py` all pass.<br>- Digest matrix (`digests.py`), for `configs/dev.yaml` and `configs/linux-h200.yaml` × absent/off/auto × profile/override retry values, candidate against `91f1b88`. The digests come from `reviewed_authorizations.runtime_config_sha256`, `r1_cli_manifests.runtime_settings_sha256`, `embedding_live_smoke._config_sha256`, `correction_runtime` `config_sha256`, and WP8 `planning_identity` with and without the store. **Only WP8 `planning_identity(include_store=True)` differs, and only in off/absent mode (the intended N3 change).** Auto-mode digests are byte-identical to `91f1b88`. A retry override changes the digest only in auto mode. Absent and off give equal digests. |
| 2 | A9-C2 + N1: the sweep resumes the committed purge reason; deletion scope comes only from that reason; the outcome is honest when a recovery write fails | **Fixed** | Round-1 replay on a *terminal* job: `transition(FAILED)` with a sharing violation on one image, then the sweep. The reason is `job_ended`, the final report is kept and the image is drained. The base invents `rights_unverifiable`.<br>Siblings, all passing on the candidate:<br>- interrupted `rights_revoked` purge, then job end: the hook resumes the rights drain, or if the hook is also blocked the sweep does;<br>- two pending rights reasons plus `job_ended`: the sweep picks `rights_expired`, then the state is completed and there are no targets;<br>- a purge interrupted twice (once directly and once in the sweep itself): no escalation and the report is kept; the third pass completes as `job_ended`;<br>- pending `job_ended`, then a real revocation notice: the rights drain still runs;<br>- completed `job_ended`, then an interrupted revocation: the sweep resumes `rights_revoked`.<br>On the base, 5 of these schedules fail. The tracked `test_committed_rights_recovery_needs_no_new_marker` covers N1: no new started marker is needed; a completion-write or inspection failure gives `revoked_drain_incomplete`. |
| 3 | R1: the absolute request deadline is compared at H in the sync and async helpers | **Fixed** | `retry_delays` captures `job.deadline_at`. `_check_release` compares it under B/L, with the result coerced before the final `local()` check. The tracked `test_forward_aware_deadline_at_h` (aware clock jumps to the deadline at H while the monotonic clock stays fixed; equal and after refuse, one microsecond before sends; both helpers) passes. MX2 and MX3 below show that the ordering and the capture are tested. `hand_off` has no caller other than the two loops. |
| 4 | N2: exact-cap equality test | **Fixed** | `test_exact_monotonic_cap_at_h` covers equal and `nextafter` below, sync and async, request and lease. The author's M6 (`>=` changed to `>`, the same as my round-1 MXC) is killed by it. I did not replay it (decision 111). |

## Findings

None at P0-P2.

## Non-blocking notes

- **N6 (behaviour change, beneficial, P3 doc):** `_revalidate_runtime_settings` (`config.py:5886`) now restores an explicit off `references` block. Before, it gave `None`.
  - Effect: for profiles with `loopback_test_security` and references off, `correction_jobs_api.py:1121-1128` now uses `references.retention_sweep_interval_seconds` where it used `None` before. The retention maintenance loop therefore runs, as it already does for every non-loopback off profile.
  - This is reasoned only; no tracked test pins it. It aligns the behaviour and is harmless, since off mode stores no automatic images. Record it at acceptance.
- **N7 (observability, P3):** in the sweep's pending branch, `purge_and_report` logs the inner `error_type` (for example `AutoReferencePurgeStateUnknownError`). The outer `_revoked_auto_reference_drain` then re-raises it as `AutoReferencePurgeError`.
  - The log and the raised type differ. The raised outcome (D known, incomplete) is the honest one.
  - The `revoked_drain_incomplete` reason code is also used for a resumed `job_ended` drain. This naming predates the fix.
- **N8 (test-design observation, not a gap):** the rights-first preference in `pending_auto_reference_purge_reason` (`correction_jobs.py:1740-1741`) is redundant. `_drain_auto_reference_images` (`:2022-2025`) already upgrades `job_ended` to a pending rights reason, so a "plain `min(pending)`" mutant would be equivalent. The redundancy is defensive and fine.
- **Residuals carried, unchanged:** N4 (one unreadable marker aborts the whole sweep; `pending_auto_reference_purge_reason` raising sits outside the per-job `try`, the same as `auto_reference_purge_state` before) and N5.

## Coverage

| Dimension | How checked | Result |
|---|---|---|
| Research evidence, configuration impact and audit (checked first) | Task file "Attempt 9 fix round 1" | Present and consistent with the code |
| Item 1, identity versus reconstruction, plus every digest consumer | Diff; grep sweep of all `model_dump`/`model_dump_json` call sites on runtime, correction and store settings (B3 GPU-ID and overlay dumps remain general by design; WP8 freeze `settings` is EvaluationSettings); digest matrix against the base; tracked B3, placement, golden and A9 tests | Fixed; only the intended WP8 change |
| Evidence hash scopes | Delta touches no scope definition; `test_evidence_hash_scopes.py` passes | Unchanged definitions; changed source hashes invalidate scoped evidence as expected |
| Item 2, recovery reason selection | Code trace (`pending_auto_reference_purge_reason`, sweep pending branch, `_mark_auto_reference_purge` early return, `_drain` upgrade, targets, job-end hook); 7 probe schedules with base control; tracked fix1 matrix | Fixed; never invents a reason, scope comes from the committed reason |
| Item 3, deadlines at H | Code trace of the U→B→L order and of coercion before the last `local()`; tracked sync/async tests; MX2 and MX3 | Fixed |
| Item 4 | Tracked equality test; author's M6 receipt | Fixed |
| Authorization and decisions 176a / 178b | Release loop unchanged apart from the extra deadline; single H; `handed` set under L; no SQL or callback after the last local check | Holds |
| Changed tests | The `test_auto_reference_a9.py` edit makes the retry-key assertions apply in **both** modes, so it is stronger | OK |
| Configuration audit | Rows against the code; no new literal beyond the classified key names and reasons; profiles unchanged | OK |
| Lifecycle and cleanup | No servers; peers are joined by the fixtures; scratch removed (below) | OK |
| Secrets | No `.secrets/` access; dummy values only | None |
| Docs | Deferred to acceptance (decision 113); code comments match behaviour | No contradiction |

## Commands and results

**Harness:** `.tmp/review-a9f1-claude/runner.py` plus the `review_guard` plugin, now deleted. It uses:
- canonical `.venv` Python with `-s -B`;
- `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`;
- a single-source forward-slash `PYTHONPATH` and a matching `-o pythonpath` (the worktree `src`, the archived `91f1b88` `src`, or a mutant copy);
- `TEMP`/`TMP`, Hypothesis storage, cache and basetemp all under the scratch tree;
- `CUDA_VISIBLE_DEVICES=-1`.

The image-correction import origin and the flags are asserted in the controller, in each xdist worker, and in the probe and digest scripts. At most 2 workers.

| Run | Result | Class |
|---|---|---|
| `-n 2` on a9, a9_fix1, a8, a8_fix1, a8_regressions, a8_storage, off_golden, artifacts, release_gate, missing_object_placement, b3_cluster_smoke, correction_jobs, evidence_hash_scopes, correction_runtime, embedding_live_smoke, r1_cli_manifests, reviewed_authorizations, sprint4_evaluation, wp8_evaluation, loopback_test_security | **4571 passed, 5 skipped** (Linux fork, B3 POSIX/ownership, directory link, symlink privilege), 1 Starlette deprecation warning, 470 s | unit / contract, CPU, real stores and peers |
| Reviewer probes (8) on the candidate | **8 passed** | probe |
| The same probes on the archived `91f1b88` source | **6 failed** (the C2 replay, 4 sibling schedules and the JSON round trip), 2 passed | base control |
| Digest matrix, candidate against base (24 configurations × 6 digests) | Differs only in off/absent `planning_identity(include_store=True)` | probe |
| MX2: aware request comparison moved after the last `local()` | **Killed**: `test_request_comparison_callback_precedes_last_local_check` [sync, async] | mutant |
| MX3: `job.deadline_at` not captured for H | **Killed**: `test_forward_aware_deadline_at_h` [0.0 and 0.01 × request × sync/async] | mutant |
| MX4: the profile payload no longer restores the references block | **Killed**: 9 placement loader round trips plus my probe | mutant |

The mutants ran on copied source trees; the worktree source was never edited. Manifest check: the 12 source and test hashes in `.tmp/a9f1/candidate-files.json` match the files, and `git diff bc13096 -- src tests` is empty.

**not_run:**
- the full suite, Ubuntu and Windows CI, and native Linux fork or ownership;
- fixed-SQLite and power-loss qualification;
- Ruff and mypy (no concrete suspicion, decision 111);
- the author's six mutants (receipts sampled; M6 supersedes my round-1 MXC);
- Hypothesis explore (no grammar or parser in the delta);
- sprint4 managed-runner identity (it needs a pool lease; the author's construction-only sibling script covers it, and the code path is a one-line projection swap);
- GPU, model, provider and network work.

**Cleanup:** I removed `.tmp/review-a9f1-claude` completely (8,518 files, 128.4 MB, zero reparse points). All my pytest runs had exited; the other Python processes on the host belong to other agents and were not touched. The tree contained the runner, guard, probes, digest script and JSON, archived base source, three mutant copies, basetemps, logs and XML. No link was followed, and no other tree was touched. After cleanup, `git status` shows only this report.

## Handoff

- **Current status:** REVIEWING. The Claude round-2 delta review of A9 fix 1 is **PASS**, with no P0-P2 findings.
- **What was already done:**
  - Dispositioned all four merged items as fixed.
  - Replayed the round-1 C2, JSON/B3, R1 and cap probes, and added the sibling schedules.
  - Compared the digest matrix against `91f1b88`.
  - Ran the tracked selection (4571 passed) and three killed reviewer mutants.
- **What the next agent must do:**
  1. The PM merges this review with the Sol review.
  2. At acceptance, consolidate the docs and lessons and record N6 (uniform retention interval for loopback off profiles) and N7.
  3. Keep N4/N5 and the fixed-SQLite and Linux qualification as visible residuals.
  4. Integrate the 13 listed paths plus the review files.
- **What must not be repeated:**
  - Re-proving items 1-4 or replaying MXC (superseded by M6).
  - Treating the redundant rights-first selection as a test gap; it is an equivalent mutant.
  - Running the digest matrix again for the same bytes.
  - Disabling the cache provider while setting `cache_dir` in a harness, which is a usage error and not a product finding.
