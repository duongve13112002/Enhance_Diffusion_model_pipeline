> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-ALWAYS-IMAGE B3a review (fresh Sonnet 5.5 reviewer, single pass)

Scope: `git diff bb0050e9 98fce996` (R-261; decisions 375, 376, 378, 382, 384). Read-only except this file. Gemini out of quota (decision 377), so one fresh Claude reviewer (243); a Gemini supplementary pass follows its reset.

**Verdict: ACCEPT.** No P0, P1 or P2. Seven P3 items; the first four should be fixed before B3b/B4 wire the source path or in B6 docs/config. None names a wrong outcome reachable today.

## Evidence run

- One limiter run, worktree cwd, pythonpath = worktree `src`: `test_deliverable_label.py`, `test_correction_deliverable.py`, `test_correction_deliverable_api.py`, `test_correction_jobs.py`, `test_correction_runtime.py`: **179 passed, 1 skipped** (links unavailable on this host, pre-existing).
- Three reviewer mutants on a scratch copy (deleted): M1 killed, M2 **survived** (F3), M3 killed.
- Reviewer probes (scratch, deleted) are cited per finding. Ruff and mypy not rerun (no concrete suspicion).

| # | Mutant | Result |
|---|---|---|
| M1 | `edit_label_for`: drop `defect_reasons` from the pass condition | killed (`test_a_completed_state_with_any_contradiction_is_never_passed[a_defect]`, Hypothesis `test_any_defect_input_never_yields_passed`) |
| M2 | `read_deliverable`: remove the sha256 re-hash against the record | **survived** (38 tests in the deliverable store and API files pass) |
| M3 | `_owned_job_or_none`: return the job for any actor | killed (`test_another_actor_gets_404_on_both_routes` both params) |

## Findings

### P3-1 Source deliverable is legal with a retained candidate; comment and report claim otherwise (`reproduced`)

- Where: `correction_jobs.py:649-665` (`_SOURCE_DELIVERABLE_FROM`, comment "every one precedes any retained candidate"), `:1584-1586`, `:1750-1792`. Report: "legal only ... (no candidate retained yet)".
- Input: manual job, state `candidate_queued` after a candidate was recorded (this is also the state after a rejected review), then `transition(..., COMPLETED_UNVERIFIED, source_deliverable_reasons=("no_edit_requested",))`.
- Observed (probe): transition accepted; deliverable `kind=source`, label `not_edited`, while `candidates_for_job` still lists ordinal 0 (reviewable, production-eligible).
- Expected: per the stated safety-bound, refused (a retained candidate exists), or the comment and report corrected.
- Impact: latent. No `src` caller passes `source_deliverable_reasons` yet (B3b/B4 will), so nothing is wrong today. The "safety-bound" classification is inaccurate. The label stays non-pass and the source proof holds, so this is not a false pass.
- Minimal fix: in `_plan_source_deliverable` (and `_verify_deliverable_plan`) refuse when `correction_candidates` has any row for the job, or reword the comment and report and add a test for the chosen rule.
- Class: state-precondition claim not enforced. Siblings probed: `awaiting_candidate_review` source (refused, tested), `awaiting_plan_review` (refused, tested), `candidate_running` (same gap as `candidate_queued`).

### P3-2 `completed` is `passed` when the candidate report cannot be ranked (`reproduced`)

- Where: `correction_jobs.py:1858` (`unmet_available = ranked or to_state is not COMPLETED_UNVERIFIED`), `deliverable_label.py:161-167` (docstring) and the B3a report ("`completed` is `passed` only with ... no missing unmet list").
- Input: manual job parked on a candidate whose hash-bound report lacks `frozen_registries` (`servable_candidate(..., registries=False)`), then accepted (`awaiting_candidate_review` -> `completed`).
- Observed (probe): final label `passed`, no reasons. With `violated=1` the same path gives `not_met` + `completed_with_defects`; with an unrankable report the cross-check cannot run and the label passes silently.
- Expected: per decision-382 wording ("unverifiable results never pass"), either `unverified` + `unmet_list_unavailable`, or an explicit statement that `completed` is the existing gate and an unreadable report adds no downgrade.
- Impact: not a path outside the existing pass gate (it is `completed`), so it does not violate S0.4's allowlist as written. It is a gap between the report text and the code on an anomalous stored report. PM to decide.
- Minimal fix: pass `unmet_list_available=ranked` for `completed` candidate deliverables too (the no-op source path has no ranking and stays unaffected). Add a test for the registries-missing accept.
- Class: fail-open on unreadable evidence. Siblings: `completed_unverified` (handled, tested), `awaiting_candidate_review` (label is not a pass, N/A), report-hash mismatch (returns no deliverable, fail-closed).

### P3-3 Single-writer AST test is bypassable; sha re-hash is untested (`reproduced` for the AST gap, mutant for the re-hash)

- Where: `test_deliverable_label.py:229-262`; `correction_jobs.py:1963-1964`; `test_correction_deliverable_api.py:186-204`.
- AST gap: the check flags only `DeliverableLabel(<positional first arg naming passed>)`. `DeliverableLabel(label="passed")` has no positional args and is not flagged (probe: the detector found 1 of the 2 constructions). A call through a module attribute (`deliverable_label.DeliverableLabel(...)`), `DeliverableLabel.from_record({"label": "passed", ...})` with constants, and class methods in `deliverable_label.py` (the module check walks only top-level `FunctionDef`) are not covered either. The implementation depends on none of this, but the single-writer invariant is weaker than its test name says.
- Re-hash: M2 survived because `_read_artifact_record` already checks the blob against the artifact row, so the second hash only matters if the record's `sha256` differs from the row (not creatable through the public API). `test_bytes_that_no_longer_hash_to_the_record_are_refused` asserts only `status_code != 200`; the real answer is 500 `deliverable_integrity_failed` for a hash mismatch (422 `correction_deliverable_invalid` for a missing file).
- Minimal fix: also scan `keywords` (`label=`), `Attribute` call targets and `from_record` dicts with a `"label": "passed"` constant; pin the tamper test to 500 and `deliverable_integrity_failed`; either test the record-vs-row mismatch (monkeypatched row) or note the re-hash as defence in depth.
- Class: weak oracle. Siblings: Hypothesis oracle (independent: it re-derives `defective` from the inputs, not the implementation) is sound.

### P3-4 `max_transaction_records` still allows 1-2 in config; the store refuses only at conclusion time (`reasoned`)

- Where: `config.py:5877` (`Field(gt=0, le=100_000)`); `correction_jobs.py:1703` (`_require_transaction_capacity(3)`).
- Input: a profile with `max_transaction_records: 2` (valid before this change, and valid per config now).
- Observed: the profile boots; every transition into `completed`, `completed_unverified` or `awaiting_candidate_review` that has a deliverable raises `CorrectionJobLimitError` after the editor already ran (store test confirms the refusal), so the job cannot conclude and no image is delivered.
- Expected: refusal at config load (`ge=3`) with a refusal test, matching decision 315 and the configuration audit. All committed profiles are 100 or 1000, so no committed profile is affected; test fixtures at 2 were raised to 3 (diff verified: only that value changed in the ten fixtures).
- Minimal fix: `ge=3` in `config.py:5877` with a missing/2/1 refusal test, or document the minimum in `configs/README`.
- Class: bound enforced late. Siblings: the `transaction_records=1` bound test is unchanged and still valid.

### P3-5 Stored image size is bounded at submission only for the source (`reasoned`)

- Where: report decision 3; `correction_jobs_api.py` `_deliverable_image_response`; `correction_jobs.py:2028-2043` (`add_artifact` checks only "non-empty bytes").
- The claim "the image is the stored artifact whose size the store already bounds at submission" is true for `SOURCE_IMAGE` (API submission limit) but not for `RAW_CANDIDATE` or `COMPOSITE_CANDIDATE`: the store applies no size cap to editor output. The route reads the whole file into memory (`read_artifact`, then a second copy in the `Response`) per concurrent request. Not capping by `max_response_bytes` is right (that is a JSON bound), but I could not find a store-level bound for candidates. Presumably the editor client's response limit applies upstream; the report should cite it.
- Minimal fix: name the upstream bound that limits editor output bytes in the report (`max_image_bytes`-style editor setting), or add a store-side size check at `add_artifact` for image kinds. Not blocking: bytes are from the project's own editor and hash-verified.

### P3-6 The 64-id limit and header budget (`reasoned`)

- Verdict on the decision to judge: `MAX_UNMET_REQUIREMENTS=64` is a protocol-bound header budget, not a hidden user choice, and it fails closed (never `passed`; `unverified` + `unmet_list_unavailable`; test `unmet-list-too-long`). Acceptable under decision 315 as classified.
- Two small points: (a) the full list is dropped from the stored record and the JSON receipt as well, although only the header needs a bound. Keeping the complete list in the record and truncating only `X-Image-Unmet-Requirements` would lose less. (b) "one record always fits a response header": the worst case is 64 x 129 bytes (about 8.3 KB) in one header value, above aiohttp's default 8190-byte field limit. Real ids are short, so a sizing note is enough.
- Header injection: not possible. Every token goes through `fullmatch` on `[a-z][a-z0-9_.:-]` or `[A-Za-z0-9][A-Za-z0-9._:-]` before it is stored or sent (probe: `"abc\n"`, `"R1\n"`, `"abc\r\nX-Evil: 1"` are all refused with `ValueError`). The sha256 is validated in `headers()`.

### P3-7 Narrow leftovers (`reasoned`, nits)

- Orphan staged blob: `correction_jobs.py:1565-1569` sets `plan = None` when a rights purge flips `completed` to `failed` inside the transaction, but the already-staged `deliverable-<sha>.blob` is neither inserted nor removed (cleanup runs only in the `except` path). A purge that starts before staging gives `plan=None` earlier (probe: no blob), so only a purge that lands between staging and the write transaction leaves a unreferenced file of at most 64 KiB. Fix: unlink `staged` when `plan` is cleared there.
- `candidates/{ordinal}` with a negative ordinal returns 404 before authentication (`correction_jobs_api.py:995-998`); it reveals nothing, but an unauthenticated caller gets 404 where the other paths answer 401.
- A `completed` job with `cancel_requested` (conclude after a cancel request, allowed by the existing transitions, tested by `test_completion_after_a_cancel_request_never_writes_a_deliverable`) is imageless: state `completed`, route 409 `job_has_no_deliverable`. Matches "no deliverable after a cancel request", but a client reading `completed` may expect an image. PM to confirm and document in B6.

## Coverage table

| Dimension | Result |
|---|---|
| False pass: other paths to `passed` | Clean. `passed` is built only in `edit_label_for`, reached from `_plan_source_deliverable` (`planning -> completed` = existing no-op gate, matching S0.4) and `_plan_candidate_deliverable` for `completed`; every other state yields non-pass labels. See P3-2 for the report-text gap |
| Header vs record; `not_met` with empty unmet | Clean. Headers come from `DeliverableLabel.headers` of the stored record; the constructor refuses `not_met` without ids and unmet ids on other labels; `from_record` re-validates |
| Evidence binding: bytes vs sha256 | Clean in effect (`_read_artifact_record` plus the second hash); see P3-3 for the redundant hash |
| Deliverable points to another job's or an unwritten artifact | Clean at write: `_verify_deliverable_plan` re-checks job, kind and sha in the write transaction; the blob row is inserted in the same transaction |
| `not_edited` without the source proof | Clean. Digest recomputed from stored REQUEST/SOURCE_IMAGE/REFERENCE_BUNDLE, equality with `request_sha256`, exactly one request and source, rows re-checked in the transaction, refused on `cancel_requested`. State precondition gap: P3-1 |
| Composite served only when certified | Clean. `_certified_composite` requires `composited` outcome, schema, zero counts (int, not bool), editor claim false, technical `passed`, digest equality, and artifact kind and job. Tamper table of 13 cases tested |
| Authorization | Clean. Both routes owner only; other actor and missing job give identical 404 `correction_job_not_found` (tested with M3 killed); `awaiting_review` served only in `awaiting_candidate_review` and only for the parked ordinal; wrong ordinal 404. Old routes keep 403 (PM decision 1) |
| Lifecycle: same-transaction write, cancel race, stale version, sweep | Clean. Rollback test removes state, event and blob; `current_deliverable` matches the latest state-changing event, state and candidate; re-park test and 8-round race test pass; retention and job-end purge keep the record; rights purge answers 409 `deliverable_revoked`. Narrow leftover: P3-7 |
| `max_transaction_records >= 3` | Store bound and refusal clean and tested; config admits 1-2: P3-4 |
| Decisions to judge | Image routes not capped by `max_response_bytes`: acceptable, upstream bound to cite (P3-5). 64-id limit: protocol-bound, fail-closed (P3-6). Header encoding: no injection (P3-6) |
| Tests honest | Clean. The S0.6 log is accurate: only `max_transaction_records` 2 -> 3 in ten fixtures; no assert loosened and no test deleted. Hypothesis oracle independent. AST test weaker than its name (P3-3) |
| Decision 315 / configuration audit | Clean apart from P3-4. Every retained literal is classified; the `_SOURCE_DELIVERABLE_FROM` "safety-bound" reason is overstated (P3-1) |

Not run by me: the full suite, the other 10 existing test files of the implementer's 15-file run, live or GPU runs (none in scope).
