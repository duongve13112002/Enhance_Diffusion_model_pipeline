> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SKIP-CAPPED: skip correction when every cap is unliftable (decision 410)

Requirements: R-008, R-165 (generate-then-correct), R-233 (`correct_when: not_passed` default), R-261 (H200 latency target <= 40 s, hard limit 1 min; unverifiable results never pass). Decisions: 410, 384(3), 386, 315, 355, 286a.
Branch `r3-skip-capped-20261016`, base `7f9019c2`. Header: Trivial `no`; scope `src/image_correction/generation_pipeline.py` (one call site), one new module `generation_correction_skip.py`, tests, docs of the `correct_when` semantics. Not allowed: GPU, network, paid calls, full suite.

## Step 0

### Facts read (source-verified, this worktree)

- Skip site today: `GenerationPipelineService._correct` (`generation_pipeline.py:4088`). It already returns `{"status": "skipped", "reason": ..., "policy": ...}` for `generation_not_deliverable` and `candidate_passed`; `_conclude_job` (3977) stores it as `job.record["correction"]` in the one terminal write. No separate digest covers that record; the job row is the record.
- Job caps are `run.caps`; `_verdict_gate` (1075) already refuses a verdict whose `cap_reasons` differ from `run.caps`, so at the skip site the two sets are equal and checked.
- `_correction_pass_is_bound` (1089) requires `not facts.job_caps`: **no job cap can ever be lifted into a pass by a correction** (decisions 286a, 344, 355). The only thing a correction can still change on a capped job is the label, and only from `not_met` to `unverified` (`_choose_deliverable` 1280: tie keeps the generation image, `prefer_second`). So a capped job whose own label is not `not_met` cannot be changed by a correction at all.
- The verdict (`generation_acceptance.py:1172-1195`) is `NOT_COMPLETED` for a hard reason (`mandatory_requirement_failed`, `blocking_new_issue`, `reference_identity_mismatch`: what a correction can fix), `NEEDS_REVIEW` for soft reasons (unverifiable requirement, new issue, uncertainty, reject/review recommendation, untrusted visual evidence, unconfirmed identity), `COMPLETED_UNVERIFIED` when the only reasons are `absent` ones (`count_route_not_attested|none|unqualified`, `claude_escalation_*`, `reference_identity_not_judged`, `identity_failed_*`) plus `capped_<cap>`.
- Cap vocabulary minted for a job with a verdict: `deadline_exceeded`, `n_incomplete`, `reference_not_assignable`, `references_not_verified`, `enhancement_timeout`, `enhancement_unavailable`, `roster_over_budget`, `identity_unreferenced`, `ledger_untrusted`, and every member of `generation_references.CAP_REASONS` (`generator_reference_limit`, `reference_binding_conflict`, `reference_transfer_unsafe`, `reference_subject_unresolved`, `reference_rights_expiring`, `cloud_references_forbidden`, `reference_not_usable`, `reference_verification_unavailable`, `merged_vlm_unavailable`, `concept_unbound`, `concept_binding_ambiguous`, `retrieval_unavailable`, `negation_scope_unproven`, `query_unsupported`). `planner_unavailable`, `verification_timeout`, `restored_after_restart` end the job without a verdict or without a live ledger and never reach `_correct`.

### 1. Unknowns and failure modes

- Over-skipping (the dangerous direction): a defect hidden among unliftable reasons would no longer be corrected. Guard: skip only when the verdict is `COMPLETED_UNVERIFIED` (acceptance itself proves no hard or soft reason exists), so no violated requirement remains; the allowlist is a second, closed gate on top.
- A new cap or reason added later must run correction, not skip it. Guard: allowlist membership is the only way to skip; a drift test classifies every cap constant.
- Reason spelling: `capped_<code>` is derived from the cap by `_code()`; the rule reads `run.caps` (already proven equal to `verdict.cap_reasons`), never the string prefix.
- Cloud budget cap (brief example): `count_route_claude_budget_refused` lives in `count_route_reading.py` and is not found in any other `src` file, so I cannot yet show it reaches a verdict reason or cap; it stays off the allowlist until shown (Q3).
- Hooks/CI: new module counts toward doc/size budgets only if documented; `correction_skipped_capped` is a new record token (grammar `^[a-z][a-z0-9_.:-]{0,127}$` holds).

### 2. Allowlist (closed, fail-closed)

`CORRECTION_UNLIFTABLE_CAPS` (job caps, all verified above to be fixed before the candidate image exists or to describe the batch/budget/reference material the correction reuses frozen):
`deadline_exceeded`, `n_incomplete`, `retrieval_unavailable`, `reference_not_assignable`, `references_not_verified`, `reference_verification_unavailable`, `merged_vlm_unavailable`, `concept_unbound`, `concept_binding_ambiguous`, `generator_reference_limit`, `reference_binding_conflict`, `reference_transfer_unsafe`, `reference_subject_unresolved`, `reference_rights_expiring`, `reference_not_usable`, `cloud_references_forbidden`, `negation_scope_unproven`, `query_unsupported`, `ledger_untrusted`, `enhancement_timeout`, `enhancement_unavailable`, `roster_over_budget`, `identity_unreferenced`.

`CORRECTION_UNLIFTABLE_ABSENT` (verdict `absent` reasons, no job cap, "no verifier for a COUNT requirement"): `count_route_not_attested`, `count_route_none`, `count_route_unqualified`.

Not on either list, so correction runs: `claude_escalation_*`, `identity_failed_*`, `reference_identity_not_judged` (a re-verification can succeed), every hard or soft reason, any unknown string.

### 3. Rule and placement

`correction_cannot_lift(verdict_status, job_caps, verdict_reasons) -> bool` (pure, in the new module). True only when all hold:
1. `verdict_status is COMPLETED_UNVERIFIED`;
2. `job_caps` is a `frozenset[str]`, `job_caps <= CORRECTION_UNLIFTABLE_CAPS`;
3. every reason in `verdict_reasons` is either `capped_<code(cap)>` for a cap in `job_caps` or in `CORRECTION_UNLIFTABLE_ABSENT` (a closed check: one stray reason makes it False);
4. `job_caps` or the absent reasons are non-empty (no limits at all means a plain failure: correction runs).

Site: `_correct`, right after the `candidate_passed` skip and before the corrector/ledger/bundle work, only under `correct_when == "not_passed"` (`always` keeps correcting every candidate: it is the deployment's escape hatch, so no new profile field). Returns `{"status": "skipped", "reason": "correction_skipped_capped", "policy": policy, "capped_by": sorted(job_caps | absent)}`. No corrector call, no `CORRECTING` state, no heavy slot.

### 4. Record, label and digest

- `job.record["correction"]` carries the skipped record above; generation `result`, `caps`, `deliverable` and the generation candidate digest are untouched. No correction digest exists (none ran); `deliverable.correction_result_sha256` stays `null`.
- Label: the same `generation_label_for` result as today for a capped job: `unverified` (reasons include the `capped_*` tokens). Never `passed` (`_correction_pass_is_bound` and the label writer both refuse a cap). `state` stays `completed_unverified`, reason `candidate_unverified`. Latency: no correction stage in the timeline.
- A restored wait keeps `restored_after_restart` (unchanged).

### 5. Input to result

| # | Verdict status, job caps, extra reasons | Result |
|---|---|---|
| 1 | `COMPLETED_UNVERIFIED`, caps `{reference_not_assignable, enhancement_timeout}` | skipped `correction_skipped_capped`; label `unverified` |
| 2 | `NOT_COMPLETED` (`mandatory_requirement_failed`), caps `{retrieval_unavailable}` (mixed) | correction runs (label can still rise `not_met` -> `unverified`) |
| 3 | `NOT_COMPLETED`, no caps (plain defect) | correction runs |
| 4 | `COMPLETED_UNVERIFIED`, caps `{reference_not_assignable, brand_new_cap}` (unknown reason) | correction runs |
| 5 | `COMPLETED_UNVERIFIED`, no job caps, reasons `count_route_not_attested, count_route_none` | skipped `correction_skipped_capped` |
| 6 | `COMPLETED_UNVERIFIED`, no caps, reason `claude_escalation_timeout` | correction runs |
| 7 | `NEEDS_REVIEW` (`mandatory_requirement_unverifiable`), caps `{n_incomplete}` | correction runs (Q1) |
| 8 | passed generation, `correct_when: not_passed` | skipped `candidate_passed` (unchanged) |

### 6. Source or profile (decision 315)

Source, classified **protocol-bound** (safety-bound for the fail-closed shape). Reason: the list is not a user or deployment choice but a mirror of an engineering fact: the correction reuses the frozen ledger, bundle and candidate set and `_correction_pass_is_bound` refuses a capped job, so these reasons cannot change. The user's choice (whether to skip at all) is already a profile value: `not_passed` skips, `always` does not. A source list that grows only by an explicit reviewed edit cannot over-skip; a profile list could be set wider than the facts allow. A drift test makes any new cap constant carry a classification.

### Questions (ranked, each with a proposed answer)

1. Should a soft-only verdict (`NEEDS_REVIEW`, e.g. `mandatory_requirement_unverifiable`) with caps also skip? Proposed: **no**, correction runs; an unverifiable row can depend on the image, and `NEEDS_REVIEW` is not `COMPLETED_UNVERIFIED`. (Structurally a capped job cannot gain a rank either way, so this only costs time, never correctness; I can widen it on your word.)
2. Is it right to count the `count_route_*` absent reasons as caps for this rule (they are no job cap, but are the "no verifier for a requirement" example)? Proposed: **yes**, as listed.
3. The brief's "cloud budget cap": `count_route_claude_budget_refused` does not visibly reach a verdict; which concrete reason should be on the list? Proposed: leave it off until a reproduced path shows it as a reason or cap.
4. `always` unchanged and no new profile field, record gets `capped_by`: confirm. Proposed: yes (adding a required field would touch every committed profile for no choice the user lacks).
5. `deadline_exceeded` on the allowlist: a job that ran out of its own deadline will not get time back from a correction. Proposed: yes.

### Plan and finish line

1. New `generation_correction_skip.py`: two frozensets plus `correction_cannot_lift`; wire into `_correct` (about 8 lines); docs: `correct_when` text in `config.py` docstring, `docs/` generation-pipeline page, `REQUIREMENTS` row note only if the PM asks.
2. Tests: table test of rows 1-8; Hypothesis property (skip only if every reason is on the allowlist, unknown reason or empty limits never skips); drift test (every `CAP_*` constant and `CAP_REASONS` member is allowlisted or in an explicit `RUNS_ANYWAY` set); `_correct` integration (corrector not called, record, state `completed_unverified`, label `unverified`); `always` still corrects a capped job.
3. Checks, once each: `test_slot` on changed and new tests, `ruff check`, `ruff format --check`, `flake8`, `mypy`; 3-8 mutants (drop a clause, widen the subset, allow empty limits, swap `<=` to intersection, skip under `always`).

Finish line: tests above green; ruff, format, flake8, mypy clean; mutants killed or listed; report with Configuration audit (row: skip rule -> `correct_when`, override test `always`, refusal test unknown value, literal class protocol-bound) and the four labels; no change to pass policy, gate logic or M3a/M3b.

Stopped here for the PM read (decision 336). No source edit made.

## PM decision (GO)

Q1 no, Q2 yes, Q3 leave `count_route_claude_budget_refused` off, Q4 yes (no new field, `capped_by` added), Q5 yes: all accepted as PM decisions pending user review. Added: invariant first; Hypothesis property over allowlist plus unknown strings; a skipped job never `passed`; `always` still corrects.

## Steps

1. New `generation_correction_skip.py`: two closed frozensets and `correction_limits` (invariant: `completed_unverified`, at least one limit, every cap and reason allowlisted, `capped_*` reasons equal to the job caps exactly).
2. Wired into `_correct` after the `candidate_passed` skip, under `not_passed` only; docs: `config.py` docstring and `docs/note/R3-always-image.md` (former open point closed). Record: `status skipped`, `reason correction_skipped_capped`, `capped_by`, `policy`. No digest or schema version covers the `correction` record (it is the job row; `job_document` passes it through), so nothing to bind or version.
3. Tests in `tests/unit/test_generation_correction_skip.py`: 11-row table, two Hypothesis properties, drift guard, three stage tests.

## Report

### Result
Correction is skipped with reason `correction_skipped_capped` only when the generation verdict is `completed_unverified`, the job has at least one limit, every cap is on `CORRECTION_UNLIFTABLE_CAPS` (23), and every other verdict reason is a `count_route_*` reason or exactly the `capped_<cap>` form of a job cap. Anything else (violated requirement, `needs_review`, unknown or misspelled reason, `claude_escalation_*`, empty limits) runs the correction. `correct_when: always` never skips. A skipped job stays `completed_unverified` with label `unverified`, no `pass_proof`, `result.passed false`, `correction_result_sha256 null`, and no correction stage in the timeline.

### Commands and checks
- `test_slot` pytest, `tests/unit/test_generation_correction_skip.py`: 17 passed (run twice: after writing, and again on the final bytes after a lint-only edit; both 17 passed).
- `test_slot` pytest, neighbours that exercise `_correct` (`test_generation_correction_stage`, `_lifecycle`, `_config`, `test_generation_deliverable`, `test_generation_reference_verification_pipeline`): 236 passed; no existing test changed.
- `ruff check` on the 4 changed files: `All checks passed!`. `ruff format --check`: `4 files already formatted`. `flake8`: no output, exit 0.
- `mypy` on the 4 files: no error in `generation_correction_skip.py`, `test_generation_correction_skip.py`, `generation_pipeline.py` or `config.py`. It prints `Found 109 errors in 10 files`, all in other untouched modules it follows into (for example `test_generation_correction_stage.py:1025`), so pre-existing and out of scope. One own error (`IDENTITY_UNREFERENCED` import) was fixed and mypy re-run once.
- Mutants (scratch copy, new test file only, `-x`): 8 of 8 killed. M1 drop status check, M2 caps need one allowlisted member, M3 empty limits skip, M4 drop reason consistency, M5 skip under `always`, M6 `planner_unavailable` joins allowlist, M7 escalation failure joins absent list, M8 wiring passes no caps.

### Configuration audit
| Value or behaviour | Validated config path | Validation | Example/profile | Override test and refusal test | Literal class |
|---|---|---|---|---|---|
| Whether a non-passed candidate is corrected | `generation_pipeline.correction.correct_when` (unchanged field) | `Literal["not_passed","always"]`, required | `configs/dev.yaml`, `linux-h200.yaml`, eval examples (unchanged) | override `always`: `test_always_still_corrects_a_capped_job_and_it_still_never_passes`; refusal of an invalid value: existing `test_generation_correction_config.py` (re-run, passed) | configurable |
| Allowlist of unliftable caps (23) | none (source) | closed frozenset; drift test `test_the_cap_vocabulary_is_fully_classified`; property tests | n/a | not a deployment choice; fail-closed refusal tests: an unknown cap and an unknown reason run the correction | protocol-bound |
| Allowlist of absent reasons (3 `count_route_*`) | none (source) | same | n/a | same | protocol-bound |
| Token `correction_skipped_capped`, key `capped_by` | none | record token grammar `^[a-z][a-z0-9_.:-]{0,127}$` | n/a | stage test asserts the record | protocol-bound |
| Models, devices, paths, workers, retries, deadlines, GPU | none touched | n/a | n/a | n/a (pure decision, no resource) | n/a |

No hidden default, no new unclassified literal, no `defect` row.

### Four labels
- **Requirements-verified:** the decision-410 rule and the PM additions (invariant, property, never-passed test, `always` test) are each covered by a named test.
- **Source-verified:** cap vocabulary and verdict reasons read from `generation_pipeline.py`, `generation_references.py`, `generation_acceptance.py`; `_correction_pass_is_bound` refuses any capped job.
- **Doubles only:** the three stage tests use scripted stages and a recording `StubCorrector`; no live inference, GPU, network or paid call.
- **not_run:** full suite (rule); Hypothesis `explore` profile; Windows plus Ubuntu CI; any live correction run; the `count_route_claude_budget_refused` path (Q3, left off the list).

### Open points
- `count_route_claude_budget_refused` stays off the allowlist; if a path into a verdict reason is shown, add it with a test row.
- `configs/README.md` line 486 and other pages still describe `correct_when` without the skip; the PM decides whether to touch them at integration.
- Files changed: `src/image_correction/generation_correction_skip.py` (new), `generation_pipeline.py`, `config.py` (docstring), `docs/note/R3-always-image.md`, `tests/unit/test_generation_correction_skip.py` (new), this file. Scratch removed; nothing left running. The PM commits.

### Follow-up: documents and project mypy (PM request)

**Documents.** Grep of `docs/`, `configs/` and `README.md` for `correct_when` and `not_passed`. Updated with one short sentence each, linking the owner [R3-always-image](../docs/note/R3-always-image.md):
- `configs/README.md` (the generate-then-correct paragraph, former line 486);
- `docs/note/N078-generation-pipeline-design.md` (line 167, design note; the Vietnamese quotation is untouched);
- `configs/dev.yaml`, `configs/evaluation/r3-gen-8gb.example.yaml`, `configs/evaluation/r3-gen-8gb-correction.example.yaml` (one comment line under the `correct_when` comment; no value changed).
Not changed: `configs/linux-h200.yaml` (key only, no description); `README.md` (no match); `docs/note/N078` line 204 (table row) and line 283 (list of pending proposals), which state only the default; `docs/note/R3-experiment-gap-audit.md` line 207 (matched the string `not_passed` as a best-effort label name, unrelated). Budgets: `tools/agent-workflow/doc_budgets.json` lists none of these files (it covers `CLAUDE.md`, `AGENTS.md`, `tasks/*` and `docs/agent-workflow.md`), so no budget applies or is touched.
Check after the edits: 2213 passed, 2 skipped (symlink creation unavailable on this host) in the 20 unit test files that read the profiles or READMEs (`test_generation_correction_config.py`, `test_generation_pipeline_config.py`, `test_generation_retrieval_config.py`, `test_editor_route_profiles.py`, `test_cli.py` and others), through `test_slot`.

**mypy, the project way.** The earlier `Found 109 errors in 10 files` came from my own ad-hoc command, which named the four changed files, including a test file; naming files overrides `files = ["src/image_correction"]` in `pyproject.toml`, so mypy checked and followed into test modules. That was not the CI command. CI (`.github/workflows/cpu-ci.yml`, step "Run mypy") runs `python -m mypy` with the repository config. Exact commands, from the worktree root, with `TEMP`, `TMP` and `MYPY_CACHE_DIR` set to scratch paths below the worktree `.tmp/` (removed afterwards):
- `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B -m mypy --platform win32` -> `Success: no issues found in 353 source files`
- `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B -m mypy --platform linux` -> `Success: no issues found in 353 source files`
So there are no mypy errors in the changed files or anywhere in `src/image_correction` on either platform, and nothing to fix. The 109 errors do not appear with the project command, so there is no base comparison to make; I did not run the ad-hoc command on base `7f9019c2` (that would need a second checkout, and git writes are the PM's). The 109 were in test modules this change does not touch (for example `test_generation_correction_stage.py`), which the CI command does not check. Ruff and flake8 on the changed Python files were clean earlier and no Python file changed since.
