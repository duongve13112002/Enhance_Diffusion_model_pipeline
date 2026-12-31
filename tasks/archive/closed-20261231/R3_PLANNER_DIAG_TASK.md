> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PLANNER-DIAG (attempt 1): why 4 of 5 e2e cases fail at the planner

Agent `sonnet-plannerdiag` (AI Engineer, Sonnet 5.5, effort high), branch `r3-plannerdiag-20261011`. Requirements: R-206, R-236, R-244. State: READY FOR REVIEW. No git writes, no `.secrets/` access, no Claude/Gemini call.

## Result in six lines

1. **Reproduced (GPU live, managed Qwen3.5-2B only, 5 prompts, 1 run each).** The planner did not fail. In 4 of 5 prompts the 2B returned ONE `global` requirement whose excerpt is the whole prompt, on both the normal and the repair call, with byte-identical replies (same `response_sha256`). The mandatory-coverage rule rejects it (`segment_not_atomic`, excerpt > 4 words), so the ledger is `needs_review` with two `incomplete_coverage` attempts.
2. **Cause class: model capability** (the 2B does not decompose a long sentence into excerpts of at most 4 words) caught by the correct fail-closed rule. Not a parser, binding, deadline or gateway defect.
3. **Code defect, separate and fixed:** `_planner_identity` required a `SUCCEEDED` attempt, so an untrusted-but-produced ledger failed the job as `planner_identity_missing` before it could reach the designed `ledger_untrusted` cap path. The docs say that case is plain text generation with a cap, never a hard failure.
4. **Fix:** an `incomplete_coverage` attempt now names the planner; the bounded attempt outcomes and the stage failure reason are persisted in the job record. No gate is relaxed (the job still ends `completed_unverified`, cap `ledger_untrusted`, never a pass).
5. **The model-capability part is NOT fixed** (nothing may be relaxed): 1 of 5 prompts passes, only on the repair call. Options for the PM are in section 7.
6. One open question for the user (section 6): a planner sequence with no ledger-bearing reply still returns a needs-review plan built from the prompt, but no model produced it, so it has no planner identity and stays fail-closed.

## 1. Research evidence

| Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|
| Live run `.tmp/plannerdiag/out/diag.json` (harness `.tmp/plannerdiag/scratch/diag_live.py`, profile E `configs/evaluation/r3-gen-8gb-e2e.local.yaml`, managed Qwen3.5-2B GGUF + projector, RTX 5070 Laptop 8151 MiB) | raw (ledger status, attempts, diagnostics, calls) | Table in section 2 | GPU live |
| `src/image_correction/requirement_planner.py` (`_plan_admitted`, `_attempt`, `render_requirement_planner_prompt`, `_feedback_text`) at this branch | code inspection | Bounded sequence: one structured shortcut, one NORMAL attempt, at most one REPAIR; without escalation the result is `_review_ledger(..., "trusted_ledger_incomplete")`, status `needs_review`, attempts kept. `INCOMPLETE_COVERAGE` is the only non-success outcome that yields a ledger | code inspection |
| `src/image_correction/requirement_ledger.py:770` and `PlannerAttemptEvidence` | code inspection | `segment_not_atomic` is blocking when no atomic excerpt (<= `max_atomic_excerpt_units`, 4 in profile E) covers a segment; attempt evidence is already redacted (digests, counts, fixed codes) | code inspection |
| Repair prompt rendered on CPU for the failing prompts | CPU live (render only) | The repair prompt carries the exact feedback, yet the model reply is identical to the first: the feedback is ignored by the 2B, not missing from the prompt | CPU reproduction |
| `docs/note/N078-generation-pipeline-design.md` lines 29 and 213 | quotation | See section 5 | documented behaviour |
| `src/image_correction/generation_pipeline.py` (~2249 cap, ~2160 failure path) and test `test_ft01_untrusted_ledger_skips_retrieval_and_enhancer_and_caps` | code inspection and test | The orchestrator already implements the untrusted-ledger path: no retrieval, no enhancement, plain generation, cap `ledger_untrusted` | code inspection |
| `src/image_correction/{flux2_private_http,gemini_reference_smoke,images_edit_served_evidence,qwen21_qualification}.py` source-hash lists | code inspection | They hash `image_generation_client.py`, `generation_registry.py`, `requirement_planner.py`; not `generation_pipeline*.py` or `generation_planning.py` | code inspection |

## 2. Reproduced cause (Q1)

Run: 5 prompts, 1 each, VLM only (no generator), 6.6-10.1 s per prompt. Evidence: `.tmp/plannerdiag/out/diag.json` (kept, 16 KB, redacted ledger evidence only; harness `.tmp/plannerdiag/scratch/diag_live.py` and mutant results `.tmp/plannerdiag/mut/` kept, 38 KB in total; all pytest basetemps, mypy caches and the mutant tree are deleted).

| Case | Attempt 1 (normal) | Attempt 2 (repair) | Reply sha256 equal | Ledger |
|---|---|---|---|---|
| e2e-001 | incomplete_coverage | incomplete_coverage | yes (`4e56f762...`) | needs_review, 1 requirement |
| e2e-006 | incomplete_coverage | incomplete_coverage | yes (`f4ff5973...`) | needs_review |
| e2e-022 | incomplete_coverage | incomplete_coverage | yes (`9050d94b...`) | needs_review |
| e2e-033 | incomplete_coverage | incomplete_coverage | yes (`3b593a18...`) | needs_review |
| e2e-027 (control) | incomplete_coverage (`34785b58...`) | **succeeded** (`2224a707...`, 3 pieces) | no | complete, trusted |

Diagnostics on the four: `planner_segment_not_atomic`, `trusted_ledger_incomplete`. Teardown: the harness process (PID 30027, recorded in `pid.txt`) exited by itself; board memory back to 0 MiB used, ports 8101/8092/8093 free; no child left.

Why the old run said `planner_identity_missing`: the ledger of those four has attempts only with outcome `incomplete_coverage`, and the old `_planner_identity` accepted `succeeded` only.

## 3. Root-cause class and sweep (Q2)

- **Class:** a deterministic coverage rule (correct, fail-closed) applied to a 2B reply that is a single whole-segment `global` excerpt; compounded by a runtime stage that treated "untrusted ledger" as "no planner identity".
- **Sibling forms probed:**
  - Parsing/validation of the reply: not at fault (the replies parse and bind; only the atomic-size rule rejects them).
  - Deadline, provider and gateway outcomes: none occurred (`calls` = 2 per prompt, no failure code).
  - Other outcomes without a ledger (`schema_failure`, `response_failure`, `domain_failure`, `deadline_exceeded`, `rate_limited`, `safety_blocked`, `provider_failure`): still fail closed, now with evidence (tests in section 8, Hypothesis property over all outcome sequences).
- **Registered prompt set exposure:** all 60 registered prompts are single-segment with more than 4 words (52 have 20 or more), so all 60 are exposed to `segment_not_atomic`; observed 1 of 5 passes, and only via the repair. Expect most of the set to end `completed_unverified` / `ledger_untrusted` with the 2B planner until the model-capability part is addressed.

## 4. The fix

| File | Change |
|---|---|
| `src/image_correction/generation_pipeline_runtime.py` | `_planner_identity` (a1 rule, superseded by attempt 2, section 13): last `SUCCEEDED` attempt, else last `INCOMPLETE_COVERAGE` attempt, else `StageFailureError("planner_identity_missing", planner_evidence(ledger))`. `plan()` returns the evidence in `PlanOutcome.evidence` |
| `src/image_correction/generation_planning.py` | New `planner_evidence(ledger)`: status, coverage verdict, trusted flag, requirement count, diagnostic codes (<= 8), per attempt (<= 8): kind, outcome, provider/model id, reply digest, unmatched/uncovered counts, Qwen failure code, schema error category/codes, escalation trigger. No prompt, reply or diagnostic message text |
| `src/image_correction/generation_pipeline.py` | `StageFailureError(code, evidence=None)` (copied); `PlanOutcome.evidence`; job record gets `planner_evidence` after a plan, and `failure_evidence` when a stage fails with evidence |

Why a separate record key: `record["planner"]` (provider/model id) is hashed into the verdict record and compared on resume; adding fields there would change bindings. The job record stays far under `MAX_RECORD_BYTES` (1 MiB): the evidence is about 5 KB in the worst bounded case (8 attempts, 8 diagnostics, all optional fields).

### Configuration impact

None. The fix adds no setting: it changes which recorded attempt names the planner and adds redacted diagnostics. The two bounds are protocol constants of the persisted evidence, not deployment choices.

### Configuration audit

| Changed value | Config path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| `MAX_EVIDENCE_ATTEMPTS = 8` | none | slice bound | none | `test_planner_evidence_is_bounded` | protocol-bound (planner sequence is at most 3 attempts) |
| `MAX_EVIDENCE_DIAGNOSTICS = 8` | none | slice bound | none | `test_planner_evidence_is_bounded` | protocol-bound |
| ledger-bearing outcomes (SUCCEEDED, INCOMPLETE_COVERAGE) | none | enum identity | none | runtime parametrized tests and property (rewritten in attempt 2) | safety-bound (only a ledger-producing outcome names a planner) |
| record keys `planner_evidence`, `failure_evidence` | none | mapping | none | failures tests | protocol-bound (job record schema keys) |
| test literals (`qwen`, `qwen-planner-N`, digests) | none | none | none | none | test-only |

Retained literals in the changed path: none unclassified; no hidden default, model, path or endpoint is introduced.

## 5. Is failing the job the designed behaviour? (Q3)

No for an untrusted ledger. Quotations:

- `docs/note/N078-generation-pipeline-design.md:29` (stage 1 diagram): "ledger untrusted -> skip 2 and 3, plain text generation, cap `ledger_untrusted`".
- `docs/note/N078-generation-pipeline-design.md:213` (failure table): "Planner ledger untrusted / incomplete | no retrieval, no enhancement, plain text generation | capped `ledger_untrusted` | planner failure cause" - the last column asks for the failure cause to be recorded, which this fix now does.
- `tasks/REQUIREMENTS.md` R-236: escalation triggers include an "untrusted ledger" after the bounded local attempt; that is a separate, configured path (`not_configured` in profile E), not a reason to fail the job.
- Decision 250b (same spirit): when a stage cannot finish, "record full diagnostics, generate from the original prompt ... never a silent pass".
- The orchestrator and the existing test `test_ft01_untrusted_ledger_skips_retrieval_and_enhancer_and_caps` implement exactly that; the runtime stage was the only place that contradicted it.
- `docs/generation-pipeline.md` does not mention `ledger_untrusted`; it states that every prompt goes through the planner (R-244). Decision 246 concerns resume, not planner failure.

## 6. Question for the user (docs are ambiguous; kept conservative)

N078 says "untrusted / incomplete". When the planner returned **no ledger-bearing reply** (two schema failures, provider failure, deadline), `requirement_planner.py:757-768` still returns a `needs_review` ledger built from the prompt's structured base (`_review_ledger(structured, attempts, "trusted_ledger_incomplete")`), so a ledger and a cap path exist. What is missing is a **model identity**: no attempt produced that ledger, and `record["planner"]` / the verdict binding assume a model did. Should the job continue as untrusted plain generation (cap `ledger_untrusted`) under a defined identity label (for example the structured extractor), or fail? Kept fail-closed (`planner_identity_missing`, with `failure_evidence`) as the conservative, reversible choice; it can never false-pass. Not observed in the e2e run.

## 7. Options if the 2B decomposition failure must be reduced (no gate relaxed; none measured)

| Option | Effect and cost | Staleness |
|---|---|---|
| Planner prompt template change (stronger "split into short phrases" instruction, few-shot) | Plausible; effect unmeasured (no extra live runs were allowed) | Stales WP13 planner evidence (prompt files are evidence-hashed) |
| Repair budget / different sampling on repair | A fixed-seed repair reproduced the identical reply four times, so more of the same repair is useless; needs a different seed or a REEVALUATION variant | `requirement_planner.py` change stales the four qualification report families in section 9 |
| Claude Haiku escalation (R-236) | Designed path for exactly this (untrusted ledger after the bounded local attempt); `not_configured` in profile E; needs user-approved call budget | Config only |
| Code-owned atomic splitter | Would make coverage deterministic but is a new semantics decision (CLAUDE.md section 10: no keyword-core) | New code, PM decision |

## 8. Checks (actual commands in the worktree, `.venv`, `PYTHONNOUSERSITE=1`, through the slot limiter, `-n 2`)

| Check | Result |
|---|---|
| Focused: `tests/unit/test_generation_pipeline_runtime.py`, `..._failures.py`, `test_generation_planner.py` | 145 passed |
| Related regression: `test_generation_pipeline*.py`, `test_generation_resume_pipeline.py`, `test_generation_jobs*.py`, `test_generation_retrieval.py`, `test_generation_enhancement.py`, `test_generation_run.py`, `test_r3_e2e_generation_driver.py`, `test_auto_reference_reader_inventory.py` | 989 passed (156 s) |
| flake8 on the 6 changed files | clean |
| `ruff check` on the 6 changed files | `All checks passed!` |
| `ruff format --check` on the 6 changed files | `6 files already formatted` |
| mypy `--platform win32` and `--platform linux` on the 3 changed `src` files (the project mypy scope is `src/image_correction`) | `Success: no issues found in 3 source files` (both) |
| Test files under mypy | Not in the project scope; 114 pre-existing errors in unchanged test lines. The one error on my lines (`failures.py:212`) was fixed |

New tests (all CPU, doubles labelled by `attempts_ledger`/`PLANNER_EVIDENCE`):
- `test_generation_pipeline_runtime.py`: untrusted incomplete-coverage ledger names its planner (last attempt) and carries evidence; seven no-ledger outcomes fail closed with evidence; SUCCEEDED wins over INCOMPLETE in either order; Hypothesis property over outcome sequences (last succeeded, else last incomplete, else fail with evidence); the existing structured-shortcut test also asserts evidence.
- `test_generation_planner.py`: `planner_evidence` records outcomes/codes/digests and no text (the diagnostic message and the prompt are absent); bounded.
- `test_generation_pipeline_failures.py`: `planner_evidence` lands in the job record of a `completed_unverified` / `ledger_untrusted` job while `record["planner"]` keeps exactly its two fields; a failing plan stage keeps `failure_evidence` and the fixed code; `StageFailureError` normalises a bad code and copies its evidence.

## 9. Evidence-hashed files changed

- Changed: `generation_pipeline.py`, `generation_pipeline_runtime.py`, `generation_planning.py` (and tests). None is in any source-hash list (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification` hash `image_generation_client.py`, `generation_registry.py`, `requirement_planner.py`).
- `requirement_planner.py`, prompts and `tests/fixtures/r3_depth_inventory.json` are untouched (no parser added). **No qualification report is staled.**
- The e2e run `runs/r3-e2e-8gb/20261011-055522/` was produced before this change: its `planning` / `planner_identity_missing` result is stale for the changed path and must be re-run, not reused.

## 10. Mutants of attempt 1 (rule replaced in attempt 2; M1-M4 not replayed) (copied allowlist tree under `.tmp/plannerdiag/mut/tree`: `src`, `tests`, `prompts`, `configs`, `contracts`, `scripts`, `tasks` + `pyproject.toml`; focused tests, `-n 2`, slot limiter)

| Mutant | Result | Killed by |
|---|---|---|
| M1 drop INCOMPLETE fallback | killed (1 failed, 39 passed in 10.07s) | `test_an_untrusted_ledger_from_incomplete_coverage_still_names_its_planner` |
| M2 prefer INCOMPLETE over SUCCEEDED | killed (1 failed, 47 passed in 9.91s) | `test_a_succeeded_attempt_wins_over_an_incomplete_one_in_either_order` |
| M3 raise without evidence | killed (1 failed, 38 passed in 10.01s) | `test_a_ledger_without_a_successful_planner_attempt_fails_closed` |
| M4 first attempt instead of last | killed (1 failed, 39 passed in 9.73s) | `test_an_untrusted_ledger_from_incomplete_coverage_still_names_its_planner` |
| M5 skip failure_evidence | killed (1 failed, 52 passed in 10.40s) | `test_a_failed_plan_stage_keeps_its_evidence_and_fixed_code` |
| M6 skip planner_evidence | killed (1 failed, 51 passed in 10.14s) | `test_the_planner_evidence_of_an_untrusted_ledger_is_kept_in_the_job_record` |
| M7 unbounded attempts | killed (1 failed, 127 passed in 19.16s) | `test_planner_evidence_is_bounded` |
| M8 trusted always true | killed (1 failed, 126 passed in 19.08s) | `test_planner_evidence_records_outcomes_and_codes_but_no_text` |
| M9 drop qwen_failure_code | killed (1 failed, 126 passed in 19.72s) | `test_planner_evidence_records_outcomes_and_codes_but_no_text` |
| M10 evidence aliased not copied | killed (1 failed, 53 passed in 9.86s) | `test_a_stage_failure_code_outside_the_allowlist_is_normalised_and_evidence_is_copied` |
| M11 unbounded diagnostics | killed (1 failed, 127 passed in 19.19s) | `test_planner_evidence_is_bounded` |
| M12 plan() drops evidence | killed (1 failed, 39 passed in 9.76s) | `test_an_untrusted_ledger_from_incomplete_coverage_still_names_its_planner` |

12 of 12 killed, 0 survived; the baseline of the copied tree was green before the first mutant (a mutant counted as killed only with a named failing test). Replay of old mutants: not applicable (first attempt).

## 11. not_run

- Full suite (CI is canonical; worktrees never run it).
- Live e2e rerun after the fix; no generator run; the fix was verified with CPU doubles only (the pre-fix live evidence in section 2 is unaffected by the fix, which touches the stage after the planner).
- Claude and Gemini calls (forbidden).
- More live prompts and any measured prompt-template or repair variant (not allowed in this brief).
- Windows-vs-Linux pytest (mypy ran for both platforms; tests ran on Windows only; CI Ubuntu is canonical).
- Documentation updates (`docs/`, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md`): docs once at acceptance. Suggested lesson: "an untrusted-but-produced artifact must reach the designed degraded path; a stage that needs a trusted attempt to name its provider turns a cap into a failure".

## 12. Workspace note for the PM

`git status` also lists `tools/agent-workflow/TASK_WFTOOLS3.md` as modified (CRLF/embedded carriage-return content). I did not edit it; do not stage it with this change.

## 13. Attempt 2 (agent `sonnet-plannerdiag2`, Sonnet 5.5, effort high): fix of the full a1 review list

Review: `tasks/R3_PLANNER_DIAG_A1_REVIEW_CLAUDE.md` (F1 P2, F2-F4 P3). No live run, no Claude/Gemini call, no git write.

**F1 fixed (class: identity derived from attempt order instead of from the producer).**

- `requirement_planner.py` (not edited) stamps every provider-authored requirement with `source.provider_id` = the `provider_id` of the attempt whose reply built the ledger (`ledger_from_planner_payload(provider_id=provider.descriptor.provider_id)`, `_attempt` ~line 921); structured requirements carry `None`. A kept local ledger after a failed Claude escalation (`~690-712`) or a window-routed Claude attempt that precedes local ones therefore keeps the local id on its requirements while the last/succeeded attempt may be Claude's.
- New rule (`generation_pipeline_runtime._planner_identity`): candidates are ledger-bearing attempts (`SUCCEEDED`, `INCOMPLETE_COVERAGE`) whose `provider_id` equals the single provider that authored the requirements. Exactly one `(provider, model)` among them is returned. Fail closed (`planner_identity_missing` plus evidence) when: no ledger-bearing attempt matches; the requirements name more than one provider (spliced); the matches carry more than one `(provider, model)`; or no requirement is provider-authored and the ledger-bearing attempts do not share one identity (a lone candidate is accepted, which keeps the structured-base ledger plus one attempt valid).
- `planner_evidence` gains `requirement_provider_ids` (sorted, bounded) so a refusal shows which producer the requirements named.

**Class sweep (sibling forms, each a tracked test):** per-request Claude incomplete over a local needs-review ledger; per-request Claude incomplete over an untrusted complete local ledger; per-request Claude incomplete after two local schema failures (Claude produced the ledger, so Claude is named); window-routed Claude `SUCCEEDED` but untrusted followed by two local incomplete attempts (local named); trusted window-routed Claude (Claude named); plain local trusted / incomplete twice / repaired; plain local with no reply (fails closed); spliced producers; one provider with two models; no authored requirement with two candidates; the structured shortcut with no attempts. These use the real `RequirementPlannerService` over the labelled doubles of `test_claude_escalation.py` (`tests/unit/test_generation_planner_identity.py`) and synthetic ledgers (`produced_ledger`) for the combinations the planner cannot reach.

**Tests replaced:** the a1 test `test_a_succeeded_attempt_wins_over_an_incomplete_one_in_either_order` and the outcome-priority Hypothesis property are removed. New: `test_the_planner_identity_is_the_attempt_that_produced_the_ledger` (12 cases) and the Hypothesis property `test_the_planner_identity_is_never_an_attempt_that_did_not_produce_the_ledger` (invariant: the returned identity is a ledger-bearing attempt of the provider that authored the requirements, else the call fails closed). The a1 mutants M1-M4 targeted the replaced rule and are not replayed.

**P3 fixed:** the docstring cites `docs/note/N078-generation-pipeline-design.md` (stage 1 and failure table); section 6 and result line 6 restated (the planner returns a needs-review ledger built from the prompt at `requirement_planner.py:757-768`; the missing piece is a model identity); the test helper `attempts_ledger` ("trusted") is now `produced_ledger`, documented as a structured-base ledger with labelled synthetic attempts.

**Configuration impact / audit:** none. No setting; `requirement_provider_ids` reuses `MAX_EVIDENCE_ATTEMPTS` (protocol-bound); `_LEDGER_BEARING_OUTCOMES` is safety-bound (only outcomes that return a ledger); test literals `qwen`, `claude-api`, model ids are test-only.

**Checks (worktree `.venv`, `PYTHONNOUSERSITE=1`, slot limiter, `-n 2`; import origin asserted in the worktree `src`):**

| Check | Result |
|---|---|
| Focused: `test_generation_planner_identity.py`, `test_generation_pipeline_runtime.py` | 69 passed |
| a1 regression set plus `test_generation_planner*.py`, `test_claude_escalation.py` | 1167 passed, 1 failed: `test_generation_jobs_api.py::test_a_timed_out_submit_still_owns_its_job` (0.1 s vs 0.4 s timing test, load-dependent); the file alone passed twice (36 passed each). Unrelated to the planner path |
| flake8, `ruff check` | clean (4 changed files) |
| `ruff format --check` | `4 files already formatted` |
| mypy `--platform win32` / `--platform linux` on the 2 changed `src` files | `Success: no issues found in 2 source files` (both) |

**Mutants (copied allowlist tree, three focused files, 110 tests, baseline green; 9 of 9 killed):** M1 any candidate regardless of producer (the a1 behaviour), M2 several producers accepted, M3 ambiguous identities accepted, M5 `SCHEMA_FAILURE` ledger-bearing, M6 `INCOMPLETE_COVERAGE` not ledger-bearing, M7 structured requirements count as a producer, M8 failure without evidence, M9 evidence drops `requirement_provider_ids`, M10 no-producer ledger filters every candidate. A tenth mutant (first instead of last matching candidate) survived because it is equivalent (the rule requires exactly one candidate identity); the redundant choice was removed from the code. Results file `.tmp/plannerdiag2/mutant_results.json` kept (small).

**not_run:** full suite (CI canonical); Hypothesis `explore` profile; Linux pytest; live runs; docs once at acceptance. Evidence-hashed files: `requirement_planner.py` untouched, the changed files are in no source-hash list, so no qualification report is staled.

## Handoff

- **Current status:** attempt 2 done (section 13): F1 and the three P3 items fixed, tests green, mutants 9 of 9 killed; waiting for the delta re-review. Profile E untouched (ignored, local).
- **What was already done:** live reproduction (5 prompts), root-cause class and sweep, runtime fix (`_planner_identity`), persisted `planner_evidence` / `failure_evidence`, 9 new test functions (13 cases), lint/type checks, mutants, live-run teardown confirmed.
- **What the next agent must do:** review the three `src` files and the tests; PM decides section 6 (no-ledger planner outcomes) and which section 7 option to pursue; re-run the 8 GB e2e (jobs now end `completed_unverified` with `ledger_untrusted` where the 2B cannot decompose, not `planning` failures); update docs/notes once at acceptance; stage only this change (not `TASK_WFTOOLS3.md`).
- **What must not be repeated:** the live planner runs (the table in section 2 is the evidence); a bigger repair budget with the same seed (identical reply four times); treating `planner_identity_missing` as a planner fault; relaxing the 4-word atomic rule or passing an untrusted ledger.
