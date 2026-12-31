> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-REF-VERIFY attempt 2 delta re-review (opus-refverify-rerev)

Reviewer: Claude Opus 5.5, effort high (`opus-qa-high`). This review covers only the delta `git diff e38fa7dd 5916e2f2` (decision 112 step 4). Worktree `r3-ref-verify-rev`, detached at `5916e2f2`.

**Verdict: ACCEPT.** Every listed finding is fixed, and the changed lines show no regression. One residual blocks the push: RM-1, a P2 review miss from round 1. It is in tracked code that the delta did not change, so under the brief it does not fail this attempt. Ubuntu CI will stay red until it is fixed.

## Finding table

| ID | Sev | Status | Evidence |
|---|---|---|---|
| Opus F1 (wrong binding) | P1 | **Fixed** | Probes P1-P4 below. `_retrieve` returns only the kept blobs (`generation_pipeline.py:2650`). If the verification record is not `verified`, or any service member was not kept, `_frozen_withheld` (`:3291`) withholds the frozen bundle. The handoff then carries no reply and no blobs, its ids are `(None, None)`, and the record names the reason. The adapter `_frozen` refuses an unkept member as a second check (`generation_correction.py:268`). Decision 286a: `_correction_pass_is_bound` refuses a job that carries `reference_verification_unavailable` (`:813`). |
| Gemini F-01 (resume, mode off then on) | P1 claimed | **Fixed** | Tracked tests on the real resume path: `test_a_job_frozen_with_verification_off_is_not_resumed_with_it_on` (real 8 GB digest, `config_changed`); `test_an_unverified_bundle_is_never_reused_under_mode_on` (`resume_reference_verification_missing`); a foreign ledger or prompt gives `resume_retrieval_unavailable`. Open question 6 is corrected. |
| Opus F2 (priority pin) | P2 | **Fixed** | The pin now reads `{"enhancement": 0, "reference_verification": 0}` and gives its reason. `test_r3_gen_enhance_deadline` is green in the suite run. |
| 286c (`unknown` verdict) | — | **Fixed** | `unknown` now maps to `dropped_reference_unknown` and is not a cap. `parse_verdicts` is unchanged, so a malformed or incomplete reply still makes the whole verification `unavailable`. The new unit tests cover one `unknown` and `unknown` on every reference. Probe P3 confirms the end-to-end result. |
| P3: ledger-digest mutant | P3 | **Fixed** | `test_a_ledger_with_the_same_prompt_but_other_requirements_is_refused` |
| P3: note text | P3 | **Fixed** | N085 states that correction reuse is conditional, plus the 286a and resume rules. |
| Gemini F-02 | P3 | **no_change_needed (confirmed)** | `vlm_selection.py:342-348`: stage `verification` always resolves to the primary `vision` connection, so the validator at `config.py:7300` matches the runtime. |
| Gemini F-04 (reply-digest count) | P3 | **Fixed** | `received[-1:]` in both places (`generation_reference_verification.py:156`, `:503`). A failed call keeps at most 1 digest, so the record never holds more digests than calls. |
| N085 rename | — | **Fixed** | No `N084` link remains outside the task-file history. The index row and the note file are present. |
| **RM-1** (round-1 review miss) | **P2** | **Residual: PM must fix before push** | `tests/unit/test_auto_reference_off_golden.py::test_off_mode_profile_digests_include_explicit_verifier_trust[configs/dev.yaml]` and `[configs/linux-h200.yaml]` fail. The pinned digest at `:123` (`73074db1…`) no longer matches; the profile now gives `13943e43…`. The h200 profile gives `30bebd60…` instead of `52516a0a…`. This passes at base `3a929196` (9 passed) and fails the same way at `e38fa7dd` and `5916e2f2`. Cause: attempt 1 added the `reference_verification` block to the profiles. Neither my round-1 file list nor the implementer's 53 files included this test. **Fix:** update the two golden digests, stating the reason (an intentional config addition), after confirming that the only digest change is the new block. |
| N-1 | P3 | Nonblocking | When `_frozen_withheld` meets an unreadable stored reply or a binding mismatch, it withholds the bundle and the correction continues text-only. Probe P5: no blob, ids `None`, job COMPLETED. This fails closed for references, so it is not a binding defect. It does differ from mode off, where the adapter raises `frozen_bundle_binding_mismatch` and the correction errors. Integrity anomalies could fail the same way in both modes. The missing dedicated test does **not** block, because both branches are proven to fail closed. |
| N-2 | P3 | Nonblocking | Mutant R1 survived: it reverts `_retrieve` to return `outcome.images`. Today it is equivalent: every consumer indexes the map by kept records (`generation_pipeline.py:970`, `:2413`; runtime `:573`, `:580`, `:696`), and correction withholds whenever a member was not kept. The filter is defence in depth. A test that pins `_retrieve`'s returned keys would hold that defence. |

## Class sweep: who reads the retrieved set after verification

I ran `rg` over `src/image_correction` for `outcome.images`, `service_bundle_bytes`, the `"service_bundle"` and `"reference"` artifact reads, `read_verified_bundle`, `reference_blobs` and `images[`. The implementer's reader list is complete:

- Every read of `outcome.images` happens inside `_retrieve`: the verifier (`:2611`), the stored references keyed by kept records (`:2637`) and the return value (`:2650`).
- The raw service reply is stored as evidence, bound to its digest. Its only reader is `_correct` at `:3204`, which goes through `_frozen_withheld`.
- The other `read_artifact` reads cover resume documents, candidates and verdicts.

No HTTP or API path serves `service_bundle` or `reference` artifacts. `generation_retrieval.py:637` already builds `outcome.images` only from the allocated references.

## Probes

Scratch copy `.tmp/rerev/copy`, run through the limiter.

- **P1, `drop_conflict` on R1, correction `always`:** the generator and acceptance each got 2 references. The handoff had blobs `{}`, service bytes `None`, ids `None` and withheld reason `frozen_member_unverified`. The record's `bundle_id` was `None`. The job ended COMPLETED: a drop is not a cap.
- **P2, timeout and stage overrun:** no reference was stored. The generator got 0 images and the handoff was empty. The cap was recorded and the job ended `COMPLETED_UNVERIFIED`, even though the correction claimed a pass.
- **P3, `unknown` on all 3 references:** the record was `verified` with 0 references, the bundle was withheld, and the job ended COMPLETED with no cap. This matches 286c and R-225.
- **P4, crash after a drop, then resume and correction:** no re-verification ran, the generator got 2 images, and the bundle was withheld from the correction.
- **P5, the two `_frozen_withheld` branches** (monkeypatched `parse_stored_bundle`): both ended with the bundle withheld, no blob and ids `None`.
- **Result:** all 7 cases passed.

## Mutants

At most 3, in the scratch copy. Focused files: `test_generation_reference_verification_pipeline`, `_correction_adapter`, `_correction_stage`, `test_generation_reference_verification`, `test_generation_resume_pipeline`; run with `-n 2 -x`.

- **R1:** `_retrieve` returns `outcome.images`. Survived (equivalent, see N-2).
- **R2:** `frozen_service_ids` ignores the withheld reason. Killed by `test_a_dropped_reference_never_reaches_the_correction[drop_conflict]`.
- **R3:** the adapter metadata `bundle_id` comes from the bundle. Killed by `test_a_withheld_frozen_bundle_reaches_the_correction_as_no_bundle`.

## Commands

Environment: canonical `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONPATH=<worktree>/src`, limiter, `-p no:cacheprovider`, basetemp under `.tmp/rerev/`. No `ANTHROPIC_*` variable was set.

- **Import origin:** `image_correction` loads from `<worktree>/src`.
- **Focused suite:** `-n 2`, 58 files: every `tests/unit/test_*.py` that imports a touched module, plus `test_json_depth` and `test_evidence_hash_scopes`. This set includes `test_r3_gen_enhance_deadline`, `test_r3_gen_8gb_profile` and `test_generation_http_client`. **2 failed (RM-1), 3523 passed, 1 warning** (512 s).
- **RM-1 check:** the test run alone, `-k explicit_verifier_trust`:
  - at `5916e2f2`: 2 failed;
  - at `e38fa7dd` (git-archive copy): the same 2 failures;
  - at `3a929196`: 9 passed.

## not_run

- **Ruff and mypy:** the author ran them once and I had no concrete suspicion.
- **Hypothesis `explore` profile:** the parser was not changed, apart from removing the `unknown` early return, which unit tests cover.
- **Full suite and CI:** owned by the PM and Ubuntu CI.
- **Live VLM:** no GPU or model calls were allowed.

Scratch `.tmp/rerev/` deleted. No process left running.
