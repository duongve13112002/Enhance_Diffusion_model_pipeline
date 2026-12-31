> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COUNT-FIX attempt 1 review (Claude)

Reviewer `opus-countfix-rev` (`opus-qa-high`), Claude Opus 5.5, effort high; decision-112 single pass, first of two reviewers (Gemini separate). Attempt `f368bc10` on base `14442f04`, branch `r3-count-fix-20261013`. R-050, R-073, R-195, R-246, R-218, R-248; decisions 295, 282, 278, 287-291, 236, 248.1.

**Verdict: RETURN** (A, B, C are P2 with concrete wrong results).

## Findings

| ID | Sev | Location | Input / probe | Observed vs expected | Impact | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| A | P2 | `src/image_correction/count_observation.py:101-129` (`text_numerals`, `is_typed`, `contradicts_text`) | Probe: `is_typed("three", EXACT, 3)`; `count_check_status(SATISFIED, "five", obs(EXACT, 7, 7))`; planner examples `requirement_planner.py:1245-1266` use the excerpts `"three"`, `"two"` | Observed: every English word numeral is untyped, and `"five"` read as exact 7 with 7 counted stays `satisfied`, neither contradicted nor typed. Expected: decision-278's English grammar already reads these (`observation_audit._numeral_span` + `_numeral_value(..., ordinal=False)` read `three`→3, `twenty-one`→21, `a hundred and one`→101), so typing should reuse it | F3 and F4 never apply to the planner's canonical COUNT excerpts. F1 lets a misread English word number pass as satisfied | Add a public wrapper in `observation_audit.py` over `_expand_hyphens`/`_numeral_span`/`_numeral_value(ordinal=False)` with its closed `_COUNT_TEXT` alphabet. Use it in `text_numerals` when there is no Nd or Han numeral. There is no import cycle (`observation_audit` does not import `count_observation`). Add tests for `three`, `twenty-one`, the `five`→7 misread, and mixed `3 and three`. Non-English word numerals stay a truthful limit (no reader exists) | reproduced (probe) |
| B | P2 | `count_observation.py:189-196` (`attested_match`); `candidate_coordinator.py:1418-1502` (`_count_attested`, line 1488) | Probe: requirement `"3 mugs"`, VLM form `at least`, counted 5 → `typed=True`, `MATCH`, `satisfied`, `attested_match=True`. `"3"` read as `at most` with 1 counted is also attested | Observed: the bound is the VLM's choice and the application never checks it, so a lenient form turns a surplus or deficit into an attested match that lifts G17 (`FINAL_COUNT_VERIFIER_ATTESTED`). Expected: an automatic pass needs an application-verified exact count | A false automatic pass under `count_verified`: an image with 5 mugs passes "3 mugs". This is the user's exact surplus case | Attest only `form is EXACT` (lenient forms stay `completed_unverified_only`). Where an ADD record exists, also require `observed == group.required_total` (`automatic_placement.py:608`). Add tests for the at-least surplus and the at-most deficit | reproduced (probe) |
| C | P2 | `generation_pipeline.py:2509-2629` (`_count_reseed`; each round calls `stages.accept` at line 2600); `generation_acceptance.py:1378` (`_escalate`) | Read the code path: `count_reseed.enabled`, `allow_cloud=true`, escalation `per_request.enabled: true` (`configs/evaluation/r3-gen-8gb.example.yaml:2244`), and the first verdict escalates | Observed: every reseed round reruns the full accept, including the decision-248.1 Claude escalation, so a job can make up to 1 + `max_rounds` calls (only the ledger's `max_calls_per_job: 3` stops it). Expected: decision 248.1 allows at most one call per generation verification, and task pre-mortem row 5.2 (`R3_COUNT_FIX_TASK.md:103`) says "F3 never adds cloud calls" | Paid cloud calls go over the approved budget. The pre-mortem claim is false. No reseed test covers escalation | Run reseed rounds with the escalation off, or refuse to reseed (new reason `escalation_spent`) once the job has escalated. Add a test that counts escalation calls across rounds. Correct pre-mortem row 5.2 | reasoned (full path; no live call) |
| D | P3 | `R3_COUNT_FIX_TASK.md` stale-evidence list; `scripts/wp9_gemini_diagnostic.py:61-79`; `scripts/wp10_vlm_live_requalification.py:54` | Compare the changed files with the hash scopes | WP9 hashes `observation_verify.py`, `verification_contracts.py`, `vlm_diagnostic.py` and `config.py`, and WP10 hashes `config.py`, but the list omits both. WP9 does not declare `count_observation.py` (a curated list; `add_counts` was already absent) | Old WP9 and WP10 evidence goes stale without a record | Add WP9 and WP10 to the stale list. Optionally add `count_observation.py` to the WP9 sources | reasoned |
| E | P3 | `candidate_coordinator.py:1492`; the F4 tests | Reviewer mutant R2 changed `matched != count_ids` to `not matched` | The mutant survived (43 passed) | No test covers a plan with one typed and one untyped satisfied COUNT | Add the mixed-plan test (expected: no attestation) | reproduced (mutant) |
| F | P3 | R-073 qualification | n/a | The F4 form choice is a live VLM behaviour. Fixing B only reduces it | Live false-pass rates are unmeasured | Add lenient-form and word-numeral cases to the pre-registered R-073 set | reasoned |

## Coverage

| Dimension | Result |
|---|---|
| F1 monotone demotion; malformed, bool, out-of-range and unknown wire values | Clean: wrong types refuse the reply; out-of-range or `unknown` values make the check unverifiable; `RequirementCheck` refuses SATISFIED with no observation or with surplus/deficit |
| F1 contradiction and typing | Finding A (English words). Nd and Han numerals are correct |
| F4 opt-in and mode | Clean: absent means `completed_unverified_only`; refused outside automatic mode |
| F4 trust | Finding B (lenient form). Trusted, live, count-revision provenance is required. Finding E is a test gap |
| F4 with editor-placed `visual` policy | Clean: `not gate_counted` excludes editor-placed jobs, so nothing is counted twice |
| F3 refusals: deadline, queueing, resume, non-count failure | Clean: `cloud_generator`, `resume_policy`, `automatic_pass` and `not_count_only` refuse. The deadline share must fit one round. Rounds use the heavy stage and queueing. `_count_only_miss` requires every miss to be a typed surplus or deficit, and a new issue blocks it (mutant R3 killed). A reseeded pass still needs its own verdicts |
| F3 cloud budget | Finding C |
| F2 split | Defensible: no delivered piece assumes F2, and the handoff is complete enough. It should note that F2 inherits finding A (typed-only surplus) |
| Defaults, golden digests, revisions | Clean: new revisions `OBSERVATION_VERIFY_V04`/`V05` and `GEN_OBSERVATION_VERIFY_V02`; defaults are off or legacy |
| Hash scopes and stale list | Finding D |
| JSON depth inventory | Clean (row added) |
| Configuration audit rows | Clean: `count_reseed.*` and `automatic_count_pass` are validated, have profiles and have override tests. `_NEW_SEED_DRAWS = 8` (`generation_pipeline.py:223`) is classified as safety-bound (a bounded CSPRNG retry); I accept that |
| HAIKU-ESCALATION attribution table | Clean: `planner_attribution.LEDGER_CAUSE_TABLE` is planner-only, so no row is correct. The extra pass reason is harmless for `wp8_contracts._REASON_OUTCOMES` |
| Security and secrets | Clean: no credential path touched |
| Docs (N087, task file) | Clean except pre-mortem row 5.2 (C) and the stale list (D) |

## Checks run

- Hypothesis explore profile on the three new test files, through `test_slot.py` with `-n 2`: **171 passed in 12.69 s**.
- Reviewer mutants (scratch copy, focused tests, `-x -n 2`):
  - R1 (drop the `observed is None` demotion): killed.
  - R2 (`matched != count_ids` → `not matched`): **survived**, see E.
  - R3 (drop the `new_issues` check in `_count_only_miss`): killed.
- Probes `p1`-`p3` (reader coverage, typing, F4 forms). They have been deleted along with all of `.tmp/rev/`.
- `not_run`:
  - live VLM and Claude (no paid calls);
  - R-073 qualification;
  - GPU;
  - full suite (worktree rule);
  - Ruff/mypy (author and PM run them; I had no concrete suspicion).

## Pending decisions (reviewer view)

- **Word numerals:** English is a fixable P2 (A) by reusing the decision-278 grammar. Other languages ("ba", "пять", "drei") are a truthful limit: the repository has no reader for them, and it should be stated in N087.
- **F2 split:** accept as a separate task pending the user ("PM decision pending user review" is correctly logged).
- **`automatic_count_pass`:** keep it optional. Enable `count_verified` only after B is fixed and F is qualified.
- **Haiku attribution:** no new row is correct.
