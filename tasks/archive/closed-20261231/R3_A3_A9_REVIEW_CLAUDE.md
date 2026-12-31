> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 attempt 9: Claude review (round 1 of the attempt-9 chain, high-risk second reviewer)

This is an agent review under user delegation (Claude Opus 5.5), not a human review. Scope: commit `91f1b88`, delta `f4864d3..91f1b88` (`e6cf9d7` only adds a review file), worktree `r3-a3`, branch `r3-a3-20261007`. I did not write the change and did not coordinate with the parallel Sol reviewer. Only this report was added. No tracked file was changed, nothing was committed or pushed.

## Verdict: FAIL

- **A9-C1 (P2, changed lines, reproduced):** the new JSON-only serializer drops two *required* store fields from every off-mode JSON dump. Production code rebuilds profiles from JSON dumps. The B3 cluster launcher now fails its dry run for off-mode correction profiles, and three tracked tests outside the author's selection fail. All three pass at `f4864d3`.
- **A9-C2 (P1, unchanged code, review miss, reproduced):** a job-end purge that is interrupted is later "recovered" by the retention sweep as `rights_unverifiable`. That deletes the legitimate derived outputs of a normally ended job. This predates attempt 9 (`f4864d3` behaves the same), so it is not a regression. It is a data-loss defect, which decision 130 says always blocks. The PM can route it as a separate task.

Items 1, 2 and 4 are fixed as specified. Item 3 is fixed for the digest but broke JSON reconstruction (A9-C1).

## Per-item disposition

| # | Merged item | Disposition | Evidence |
|---|---|---|---|
| 1 | Exact-reason D; inspection failure is explicit unknown; observed D preserved; public, locked and API; recovery drains when D is durable | **Fixed for the revocation entry points.** Recovery under write failure is a pre-existing gap (note N1). | The tracked a9 matrix passes. My probes: R2-C1 sibling "marker write failure after job_ended" (pre-commit gives 409 not_committed; post-commit gives incomplete; post-commit plus unreadable reconcile gives 503 unknown) passes on the candidate and fails at base. A real missing payload, of either the earlier `job_ended` marker or the requested marker, gives unknown (503) on the candidate and not_committed at base. Unknown, then repaired storage, then a same-reason retry completes, drains the derived output and gives 204, for both public and API. Sweep of every marker-derived durability use: see the coverage table. |
| 2 | Monotonic cap checked at H, sync and async; expiry during validation refuses; rollback cannot extend it | **Fixed** | `_check_release` samples `time.monotonic()` after `require_current()` under B, before the final `local()` check, with no SQL under L. Probe `test_cap_exactly_at_h`: the cap is exactly 100.02. Equal to the cap refuses with "retry deadline expired" and zero sends; one ulp below sends once. Same result sync and async. Base sends in the equal case. `hand_off` has no other caller (only the two release loops), so `_retry_deadline` is always set. |
| 3 | Retry fields omitted when off; off golden unchanged; on-mode impact only where intended | **Digest fixed; regression A9-C1** | `test_auto_reference_off_golden.py` passes unchanged. A control copy without the serializer fails 9 golden cases, as expected. Its JSON-reconstruction side effect is A9-C1. The WP8 planning-identity sibling is note N3. |
| 4 | A test kills the catch-any-refusal retry mutant | **Fixed** | `test_nonbusy_refusal_is_not_retried_or_relabelled` asserts exactly one reservation and a non-busy type (sync and async); it passed. The author's M5 kill was not replayed (decision 111). |

## Findings

### A9-C1 — P2 — off-mode JSON dumps are no longer valid profiles (B3 launcher and tracked tests)

- **Class:** an evidence projection is applied to a general serializer. Omitting *required* fields makes JSON dumps lossy, but the codebase reconstructs settings from them. This is a sibling of R2-C2: the digest fix changed every JSON consumer, not only the digests.
- **Location:** `src/image_correction/config.py:4809-4819` (`omit_off_handoff_policy`, `when_used="json"`). Consumers:
  - `src/image_correction/b3_cluster_smoke.py:1220-1226`: `model_dump(mode="json", include=...)` builds the documents.
  - `src/image_correction/b3_cluster_smoke.py:1366-1368`: the document is written as YAML and loaded with `load_service_settings`.
  - `src/image_correction/config.py:5857-5870`: `runtime_settings_profile_payload`, documented as "a profile mapping that `load_runtime_settings` accepts". Its default mode is `json`.
- **Steps:** run the reviewer harness (below) with `tests/unit/test_missing_object_placement.py::test_profiles_declare_placement_and_dev_enables_it_conservatively`, `tests/unit/test_b3_cluster_smoke.py::test_dry_run_validates_six_overlays_and_removes_credentials` and `::test_overlay_identity_devices_and_shared_lease`. Do this on the candidate, on the archived `f4864d3` source, and on a candidate copy with only the `@model_serializer` decorator removed. Probe `test_off_profile_payload_round_trips_through_validation` loads `configs/dev.yaml` (references `off`) and then calls `RuntimeSettings.model_validate(runtime_settings_profile_payload(settings))`.
- **Observed:**
  - Candidate: all 3 tracked tests fail. The placement test raises `ValidationError: correction.store.handoff_max_attempts / handoff_retry_backoff_seconds Field required`. The B3 dry run reports `outcome == "failed"` instead of `dry_run_validated`. The probe shows that the payload's store keys lack both fields and that validation fails.
  - Base `f4864d3`: all 3 pass.
  - Candidate without the serializer: all 3 pass, and the 9 off goldens fail.
- **Expected:** off-mode JSON reconstruction keeps working, and the off-mode digest stays equal to the goldens.
- **Wrong outcome:**
  - Ubuntu CI goes red on tracked tests.
  - The B3 cluster smoke (the documented GPU smoke launcher for the user's server) refuses every off-mode correction profile at overlay validation. All ten tracked profiles are `off`.
  - `runtime_settings_profile_payload` breaks its documented contract.
  - The handoff's audit row ("Python dumps retain required keys") misses that JSON dumps are also reconstructed. The author's selection did not include `test_missing_object_placement.py` or `test_b3_cluster_smoke.py`.
- **Evidence:** reproduced (candidate, base control and serializer-removed control; Windows CPU).
- **Minimal class fix:** keep the general JSON dump lossless and apply the omission only where the off-mode identity is computed. Either:
  - use a digest-only projection helper shared by `reviewed_authorizations.runtime_config_sha256` and `correction_runtime` `config_sha256`, both of which hash `settings.model_dump(mode="json")`; or
  - use a serialization context flag that only those digests set.

  Re-adding the keys in each reconstruction consumer is the weaker alternative, because a later consumer would hit the same trap. Then run `test_auto_reference_off_golden.py`, `test_missing_object_placement.py`, `test_b3_cluster_smoke.py` and `test_auto_reference_a9.py::test_retry_digest_changes_only_in_auto_mode`.

### A9-C2 — P1 (review miss, unchanged code) — retention sweep escalates an interrupted job-end purge and deletes legitimate outputs

- **Class:** recovery reason selection. The sweep treats any `started` state as a failed rights revocation, so normal job cleanup is upgraded into a rights drain. This violates the T4 invariant "Normal job cleanup retains legitimate output".
- **Location:** `src/image_correction/auto_reference_artifacts.py:267-269` (`if state == "started": reason = "rights_unverifiable"`), combined with `src/image_correction/correction_jobs.py:2021-2026`: a non-`job_ended` reason drains `_AUTO_REFERENCE_DERIVED_KINDS`, which include raw and composite candidates and the final report. `auto_reference_purge_state` returns `started` for a pending `job_ended` marker (`correction_jobs.py:1730-1731`).
- **Steps (probe `test_interrupted_job_end_purge_then_sweep_keeps_legitimate_outputs`):**
  1. `prepared_at(tmp)`.
  2. `add_artifact("job-1", FINAL_REPORT, "application/json", ...)`.
  3. Patch `Path.unlink` to raise `PermissionError` for one automatic image only (a Windows sharing violation). This is the same technique as the tracked `test_failed_revocation_purge_is_durable_and_retried_before_expiry`.
  4. `purge_auto_reference_images("job-1", reason="job_ended")` raises `AutoReferencePurgeError`. The markers are now `({"job_ended"}, set())` and the state is `started`.
  5. Remove the patch and call `sweep_auto_reference_retention(store, now=...)`.
- **Observed (candidate and base `f4864d3`, identical):** the sweep returns reason `rights_unverifiable`. The markers become `({"job_ended", "rights_unverifiable"}, {"rights_unverifiable"})`, and the final report file is deleted.
- **Expected:** the sweep resumes the outstanding `job_ended` drain. It removes only the automatic images and keeps the outputs.
- **Wrong outcome:** after any transient failure of the job-end image purge (U still held, an unlink sharing violation, a directory check), the next service-recovery sweep permanently deletes a normally finished job's corrected images and reports. It also records a fabricated rights reason.
- **Evidence:** reproduced; base control reproduced. Introduced when rights purges began draining derived outputs (`60456720`). It is not an attempt-9 regression.
- **Minimal fix:** in the sweep's `started` branch, resume the outstanding reason instead of inventing one: `pending = started - completed`; `reason = min(pending - {"job_ended"})` if any rights reason is pending, else `"job_ended"`. This mirrors `_drain_auto_reference_images`' "never downgrade" rule. The same change makes rights recovery non-writing (note N1). Add a tracked test with the probe's steps.

## Non-blocking notes

- **N1 (pre-existing, P3):** the sweep needs to publish a new `rights_unverifiable` marker before it drains a job with a durable `rights_revoked` D.
  - If that write fails (probe: `OSError` disk full, or a peer holding B with a 20 ms writer timeout), the derived output stays on disk.
  - The base behaves the same, but reports `AutoReferencePurgeError`.
  - The candidate now reports `AutoReferencePurgeNotCommittedError` for a job whose rights revocation is durable. By A9's reason-exact semantics that is true for the synthetic sweep reason, but misleading to an operator.
  - The A9-C2 fix removes both problems.
- **N2 (test gap, P3):** reviewer mutant MXC (`>=` changed to `>` in the final cap comparison) survives the tracked `test_monotonic_cap_expires_during_validation_before_h`, because 100.03 is strictly greater than the cap. Only my exact-at-cap probe kills it. Add an equality case.
- **N3 (residual, R2-C2 sibling, fix1 code):** `wp8_evaluation.planning_identity(include_store=True)` hashes `correction.store.model_dump(mode="json")` directly (`wp8_evaluation.py:1044`). The parent serializer does not apply there, so off-mode planning identity still includes the retry fields. A WP8 run frozen before fix1 is refused with `QWEN_PLANNING_IDENTITY_DIFFERS`. That is fail-closed. Fold it into the A9-C1 digest-projection fix or record it.
- **N4 (pre-existing):** one unreadable marker of any job makes `auto_reference_purge_targets` raise. That aborts the whole retention or revocation sweep for every job. It is unchanged in class: A9 only rewraps the error type.
- **N5:** a permanently corrupt *earlier* marker for a job (for example the `job_ended` payload) makes every later rights revocation of that job answer 503 until an operator repairs storage. This is honest and fail-closed (use and derived reads are refused), but there is no operator tooling. Document it with the unknown-outcome guidance.

## Coverage

| Dimension | How checked | Result |
|---|---|---|
| Research evidence, configuration impact and audit present (checked first) | Task file "Attempt 9" | Present. Audit row on JSON reconstruction is wrong (A9-C1). |
| Marker durability: `_mark_auto_reference_purge` initial, partial and reconcile reads | Code trace; tracked a9 tests; probes for marker write failure after job_ended (3 phases × public and API), real missing payload (2 victims × 2 entries), and unknown then retry (2 entries); base control | Fixed. Base fails the same probes. |
| Every place that derives durability or state from markers | `auto_reference_purge_state`, `auto_reference_purge_targets`, `read_artifact` derived refusal, `_drain_auto_reference_images` pending-rights logic, `_auto_reference_purge_marked` (deny-only SQL), `check_auto_reference_use`, `reviewed_authorizations` (589, 681), `candidate_coordinator:554`, `_purge_auto_references_at_job_end`, `purge_and_report`, both sweep functions, API mapping (`correction_jobs_api.py:1016-1023`) | No new success-from-any-marker classifier. Deny paths stay fail-closed. A9-C2, N1 and N4 are pre-existing. |
| Concurrency with spawned SQLite peers | Assigned a8, fix1 and a9 peer tests; my peer probes (interrupted D, peer holding B during the sweep) | No regression |
| Item 2: cap at H, async path, exactly at H, rollback | Code trace (U → B → L, no SQL or I/O under L, clock calls before the final `local()`); tracked sync, async and callback tests; probes at equality and one ulp below | Fixed (N2) |
| Authorization and decision 176a | Release loop unchanged except the cap; single H owner; `handed` set under L | Holds |
| Evidence and digest impact | Off golden (candidate and serializer-removed control); JSON consumers sweep (`b3_cluster_smoke`, `runtime_settings_profile_payload`, `wp8_evaluation`, `correction_runtime`, `embedding_live_smoke`, `sprint4_evaluation`) | A9-C1; N3 |
| Configuration audit | Store fields unchanged (strict, required, ten profiles 3 / 0.05). Serializer row checked against consumers. Literals: the two key names (protocol-bound), the `json` scope | A9-C1 |
| Lifecycle | Peers joined by context managers; no reviewer processes left (process-table check) | OK |
| Tests and mutants | Assigned selection; author's six mutants not replayed; reviewer mutants: MXA (partial-observation set emptied) killed by 6 partial tests; MXB (reconcile ignores observed reasons) killed by 3; MXC (`>` at the cap) survived the tracked test and was killed by my probe | Adequate except N2 and the missing JSON-consumer modules (A9-C1) |
| Secrets | No `.secrets/` access; dummy test values only | None |
| Docs | Handoff phase table and sweep table read. Public docs are deferred to acceptance (decision 113). | No contradiction except the A9-C1 audit row |

## Commands and results

The harness is `.tmp/review-a9-claude/run.ps1`, now deleted. It sets:
- `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`;
- `PYTHONPATH` and `-o pythonpath` to the selected source tree (worktree `src`, or an archived or copied tree), with forward slashes;
- `TEMP`/`TMP` and the Hypothesis storage under `.tmp/review-a9-claude`, and `CUDA_VISIBLE_DEVICES=-1`.

It runs the canonical `.venv` Python with `-s -B` through a launcher that loads a guard plugin. The plugin asserts the `image_correction` origin in the controller and in each xdist worker, and relocates the conftest `project_tmp` into an owned `.tmp/tests/review-a9-claude-owned`. Spawned peers assert their own origin. Basetemp is under the scratch tree. At most 2 workers.

| Run | Result | Class |
|---|---|---|
| `-n 2` on `test_auto_reference_a9.py`, `test_auto_reference_a8.py`, `test_auto_reference_a8_fix1.py`, `test_auto_reference_a8_regressions.py`, `test_auto_reference_a8_storage.py`, `test_auto_reference_off_golden.py`, `test_auto_reference_release_gate.py`, `test_correction_jobs.py`, `test_evidence_hash_scopes.py` | **320 passed, 2 skipped** (Linux fork; directory links), 259 s | unit / contract, CPU, real spawned store |
| Probes (20 cases) plus 3 tracked serializer-consumer tests on the candidate | Probes: 4 failed (A9-C2, N1 × 2, payload round trip / A9-C1) and 16 passed. Tracked consumers: 3 failed (A9-C1) | probe |
| The same on archived `f4864d3` source | The 3 tracked consumers pass. A9-C2 is identical. Phase and cap probes fail at base, which confirms the A9 fixes | base control |
| Candidate without the serializer: the 3 tracked consumers plus the off golden module | Consumers pass; 9 goldens fail | control |
| MXA, MXB (focused a9 partial and observed tests); MXC (tracked cap test, then my exact-at-H probe) | MXA killed (6); MXB killed (3); MXC survived the tracked test and was killed by the probe (2) | mutant |

`test_missing_object_placement.py::test_profile_payload_round_trips_through_the_loader` fails under my harness at **both** base and candidate, with different errors: a settings inequality at base, and missing fields on the candidate. I do not count it as evidence.

**not_run:**
- Full suite and Ubuntu or Linux CI; native Linux fork.
- Fixed-SQLite qualification.
- Ruff and mypy: no concrete suspicion (decision 111).
- The author's six mutants and earlier MR1-MR3 replays (their tracked behaviour tests ran).
- `--hypothesis-profile=explore`: no grammar or parser changed in the delta.
- The R2-C1, R2-C2 and mutant-gap replays: they are superseded by the tracked `test_unrelated_marker_never_establishes_this_revocation`, `test_auto_reference_off_golden.py` and `test_nonbusy_refusal_is_not_retried_or_relabelled`, all of which passed.
- GPU, model, provider and network work.

**Cleanup:** my reviewer trees are deleted:
- `.tmp/review-a9-claude`: 4,723 files, 98.6 MB, no reparse points;
- `.tmp/tests/review-a9-claude-owned`: 75 files, 7.1 MB.

No shared tree was touched. `git status` shows only this report.

## Handoff

- **Current status:** REVIEWING. Claude round-1 review of attempt 9 is FAIL on A9-C1 (P2, changed lines) and A9-C2 (P1 data loss in unchanged code, review miss).
- **What was already done:**
  - Dispositioned all four merged items: 1, 2 and 4 are fixed; 3 is fixed for the digest only.
  - Ran the assigned selection (320 passed).
  - Ran 20 probe cases with base and serializer-removed controls, and 3 reviewer mutants.
  - Swept every marker-derived durability use and every JSON-dump consumer.
- **What the next agent must do:**
  1. Replace the general JSON omission with a digest-only projection: the off goldens stay unchanged, and JSON dumps stay loadable. Add `test_missing_object_placement.py` and `test_b3_cluster_smoke.py` to the selection, and decide on N3.
  2. Make the retention sweep resume the outstanding purge reason (fixes A9-C2 and N1), with a tracked test for an interrupted job-end purge followed by a sweep.
  3. Add the exact-at-cap case (N2).
  4. The PM triages A9-C2 as a review miss: it can run in this chain or as a separate task, but it must not ship unfixed.
- **What must not be repeated:**
  - Applying an evidence-only omission to `when_used="json"` serialization of required fields.
  - Treating "Python dumps reconstruct" as covering JSON consumers.
  - Re-proving items 2 and 4 or the exact-reason matrix.
  - Counting the round-trip test's base failure as evidence.
  - Running pytest with a multi-entry `PYTHONPATH`: the a8 peer asserts a single source path.
