> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 P7: WP8 harness implementation (code only, no GPU)

## Acceptance

Attempt 3 is **accepted in CPU/source scope**, pending the single final Opus review. Documentation is updated once under decision 113; historical attempt records below retain their original status/evidence.

| Review file (plain name) | Verdict |
|---|---|
| WP8_REVIEW_SOL61.md | FAIL, F1-F7 |
| WP8_REVIEW_GEMINI38.md | READY |
| WP8R2_REVIEW_SOL61.md | FAIL, F5 only |
| WP8R2_REVIEW_GEMINI38.md | READY, bounded F4/F6 |
| WP8R3_REVIEW_SOL61.md | READY for F5 CPU/source delta |
| WP8R3_REVIEW_GEMINI38.md | READY for attempt-3 delta |

Residuals: verification replay is `not_run: no_verification_replay_seam`; stage thinking gates stay off without matched per-stage measurements; reference-plus-width dilation is unsupported. Recovered rows stay lifecycle-incomplete and recovered timing is never measured evidence. Conservative raw `PLAN_READY` remains unprocessed until reviewed execution. The PM readiness fix `12852d9` is included. No GPU, quality, performance or release acceptance follows from these reviews.

GPU live: `not_run`; Linux live: `not_run`; CI: `not_run`. Final Opus review: FAIL on one P2 integration finding, F-OP1. `PLACEMENT_WIRE_CODES` lacked N1's `placement_modifier_uncertified`; the PM fixed it in the merge commit, and the grounding tests pass on the merged tree. Everything else in that review was clean. Private publication and upstream enhancement/generation: `not_run`. Do not repeat closed repairs or unchanged mutant runs. Next: the final GPU batch. See [architecture](../docs/architecture.md#wp8-matched-editor-evaluation-harness-r2-p7), [operator commands](../tests/CPU_GPU_TEST_PLAN.md#wp8-editor-comparison-operator-run) and [decisions/configuration audit](archive/implementation-notes_THROUGH_R2.md#2026-10-03-r2-wp8-harness). No configuration changes in this documentation delta; existing audits below remain applicable.

## Attempt 3 (tier 4, Astra budget 2 of 3)

### Task brief (AGENT_TASK_TEMPLATE)

- **Task name:** F5 completeness accounting redesign after the final review round.
- **Responsible role:** implementer, Codex; user-assigned GPT-6 Astra.
- **Task difficulty and assigned model:** high-risk accounting, tier 4; no delegated review round.
- **Reasoning effort and reason:** inherited session setting; receipt/phase provenance and fail-closed completeness.
- **Preloaded skills:** repository task template; no applicable installed audit/handoff skill.
- **Objective:** count processed rows only from explicit terminal receipt/phase combinations before display mapping; delivery cannot upgrade accounting.
- **Current status:** REVIEWING (PM disposition, no new review round); F5 implementation and CPU verification complete. Branch `wp8h-20261003`, base HEAD `653c6f3e3f4d4e9898ebf7d2b7700a56a2f4114d`, initially clean; three tracked files changed, uncommitted.
- **What was already done:** read Attempt 2, Sol's F5 reproduction and logs, sealed receipt/report/delivery callers, contracts, plan and relevant tests.
- **Scope and affected files:** `wp8_report.py`, tracked focused regressions, this intermediate task record (decision 113).
- **Expected output:** uncommitted CPU candidate, checks, 3-5 focused mutants, frozen manifest and cleaned scratch.
- **Acceptance criteria:** receipt allowlist invariant; native/reference/cancel regressions; generated mixed-row property; positive controls; sibling sweep; static checks on both type platforms; manifest `bad 0`.
- **Constraints and security cautions:** canonical read-only venv; no secrets, junctions, GPU/models/network/providers/install, full suite, commit or push. Only owned scratch/process cleanup.
- **What must not be repeated:** closed F1-F4/F6/F7 repairs, unchanged mutants, further review rounds or historical evidence rebinding.

### Configuration impact

No deployment setting changes: model/provider/artifact/endpoint/device/topology/dtype/memory/workers/concurrency/batch/geometry/inference/seed/retry/deadline/cache/temp/output/lifecycle configuration is unchanged. Existing `WP8Settings` and `configs/evaluation/wp8.example.yaml` still select the frozen row dispositions and required phases. The new terminal outcome/reason/stage allowlist is **safety-bound**: unknown or unfinished work must never acquire a complete comparison label. It is not operator-configurable. The report and delivery share the same named completeness gates; no material default is introduced. Tests use labelled synthetic receipts and local synthetic delivery records only.

### Implementation plan and invariant

1. Classify the latest validated sealed receipt together with its frozen phase disposition, before constructing presentation-mapped rows. A missing receipt or an unknown outcome/reason/stage combination is unprocessed. PLAN_READY and candidate-pending receipts are unprocessed, including mapped `plan_review_decision_absent`.
2. Compute one run accounting verdict, requiring every frozen row to be accounted for plus grounding and dilation-selection records. Reuse it in the gallery/report/packet and named delivery gates. Delivery changes only its own gate.
3. Track Sol's three real sealed-run siblings, terminal positive controls and a generated mixed-row iff property; record optional-phase and NOT_RUN siblings explicitly.
4. Run serial focused tests, static checks, 3-5 isolated changed-line mutants; self-review, remove owned scratch, preserve reports and freeze/verify the manifest last.

### Completion report

F5 now has one `_accounting_verdict` over the latest sealed receipts and frozen slots, calculated before `_RowView` presentation mapping. All rows, including excluded rows, need explicit receipt evidence. `run_accounting` persists that verdict; HTML, private-packet HTML and report JSON use the same named accounting/scoring/lifecycle gates. `record_delivery` copies those gates unchanged and sets only delivery. Missing gates or non-boolean truthy values cannot complete a comparison. No F1-F4/F6/F7 runtime path was changed.

### Terminal allowlist and reasons

All entries below are **safety-bound**, not operator settings. Outcomes and stage names themselves are existing protocol identifiers. Unknown pairs, absent receipts, `PLAN_READY` (including planner-only rows), candidate-pending states and any unlisted NOT_RUN reason are unprocessed. There is no blanket exemption for a terminal-looking outcome.

| Receipt outcome / reason | Required context | Why it is processed |
|---|---|---|
| COMPLETED / `candidate_accepted_by_review` | review stage, one generation | Recorded completed candidate review |
| COMPLETED / `candidate_accepted_automatically` | execute stage, one generation | Existing durable automatic acceptance is a completed execution |
| REVIEW / `evaluation_candidate_not_production_eligible` | review stage, one generation | Reviewer accepted the evaluation-only candidate; this is not production eligibility |
| REJECTED / `candidate_rejected_by_review` | review stage, one generation | Explicit final reviewer rejection |
| REJECTED / `candidate_rejected_by_gate` | execute stage, one generation | Terminal quality gate rejection |
| REJECTED / `evaluation_candidate_not_production_eligible` | execute stage, one generation | Existing durable outcome mapping records this refusal; it is not success |
| NO_OP / `planning_no_op` | plan stage | Completed source-only no-op; no manufactured generation |
| REVIEW / `placement_review_required` | plan/execute/review receipt | Recorded placement permission stop required by the plan |
| REVIEW / `planning_requires_review` | plan/execute/review receipt | Recorded terminal planning review stop; sealed without a later fork, per `row_is_open` contract |
| REVIEW / `plan_ready_not_authorized_for_frozen_disposition` | plan/execute/review receipt | Explicit refusal to authorize an edit for the frozen non-edit disposition |
| REVIEW / `candidate_routes_exhausted` | plan/execute/review receipt | Recorded route exhaustion stop, no pending candidate review |
| UNSUPPORTED / `candidate_route_unsupported` | plan/execute/review receipt | Runtime has explicitly refused the route capability |
| FAILED / `watchdog_triggered` | plan/execute/review receipt | Recorded watchdog failure is a result, not missing work; lifecycle remains separate |
| FAILED / `watchdog_escalated` | plan/execute/review receipt | Recorded watchdog escalation; cannot bypass lifecycle evidence |
| FAILED / `candidate_artifact_invalid` | plan/execute/review receipt | Recorded candidate evidence failure |
| FAILED / `plan_review_dispatch_refused` | plan/execute/review receipt | Explicit dispatch refusal, unlike ambiguous/unresolved dispatch |
| FAILED / `candidate_support_probe_failed` | plan/execute/review receipt | Explicit failed support preparation |
| TIMED_OUT / `job_deadline_exceeded` | plan/execute/review receipt | Recorded terminal job deadline |
| TIMED_OUT / `candidate_deadline_exceeded` | plan/execute/review receipt | Recorded terminal candidate deadline |
| CANCELLED / `cancellation_acknowledged` | plan/execute/review receipt | Recorded acknowledged cancellation, not merely requested cancellation |
| NOT_RUN / `stale_evidence_decision_121` | zero-call prepare; exact frozen outcome and reason | Plan-selected stale Qwen exclusion |
| NOT_RUN / `qwen_main_cases_only_decision_131` | same | Non-main Qwen work is excluded by decision 131 |
| NOT_RUN / `reference_evidence_stale` | same | Reference route lacks the required qualification |
| NOT_RUN / `c2_blocked_no_continuation` | same, or exact recorded grounding continuation reason on a placement row | Plan excludes continuation while C2 is blocked |
| NOT_RUN / `no_verification_replay_seam` | zero-call prepare; exact frozen outcome and reason | Explicitly unavailable verification experiment |
| NOT_RUN / `thinking_stage_not_measured` | same | Explicit profile exclusion of that thinking stage |
| UNSUPPORTED / `references_unsupported` | same | Frozen reference capability refusal |
| UNSUPPORTED / `references_not_qualified` | same | Frozen reference capability has not been qualified |
| REVIEW / `reference_applicability_wrong_version` | same | Frozen fixture's explicit applicability rejection |
| NOT_RUN / `c2_grounding_gate_not_passed` | zero-call prepare, placement row, exact recorded grounding continuation reason | Recorded grounding gate refuses continuation |
| NOT_RUN / `continuation_requires_separate_freeze` | same | Plan requires a separately authorized future run |
| NOT_RUN / `requalification_failed` | zero-call prepare, Qwen main row, exact refused admission reason | Recorded Qwen admission refusal |
| NOT_RUN / `qwen_profile_invalid` | same | Explicit invalid-profile admission refusal |
| NOT_RUN / `qwen_planning_identity_differs` | same | Explicit incompatible-planning admission refusal |

`phase_not_reached` is **not** allowlisted: the current frozen plan expresses optional work through the named exclusions above, and grants no row a generic unreached-phase exemption. A missing receipt cannot impersonate an intentional skip. `plan_review_decision_absent`, `qwen_admission_not_reached`, `step_baseline_missing`, unknown reasons and raw PLAN_READY all remain incomplete. Newly introduced terminal reasons need a justified allowlist change rather than automatic acceptance. This conservative accounting does not change row execution, reopening rules or presentation outcomes.

Source evidence: `wp8_contracts.outcome_for_state`, `expand_main_matrix`/`expand_linked_strata`, `wp8_evaluation.plan_outcome`/`row_is_open`/`admit_qwen`, `wp8_live._candidate_outcome`/`_review_outcome`/`run_ground_phase`, and `candidate_coordinator`/`correction_runtime` receipt writers. No external library API or dependency was added.

### Sibling sweep

| Sibling | Evidence and expected result |
|---|---|
| Zero receipts | Existing `test_prepare_seal_report_does_not_claim_measured_or_complete`; generated missing receipts; even excluded slots need their receipt |
| Native / reference / cancellation plan siblings | Tracked `test_f5_plans_without_decisions_cannot_complete`: exact 14 / 1 / 3 mapped absent decisions; accounting, both HTML forms, report and local delivery remain incomplete |
| Unreached include-mode Qwen | `test_f5_missing_work_cannot_complete[qwen]`; real family seal, no admission, no receipt-based completion |
| Pending candidate | Same test `[candidate]`; no completed reviewed execution |
| Missing grounding / selection | Same test `[ground]` / `[selection]`; each mandatory phase independently blocks accounting |
| Unmatched begin / owned cleanup / resource release | `test_f5_terminal_rows_do_not_hide_unfinished_lifecycle`; accounting may be complete but lifecycle, gallery and delivered comparison stay incomplete |
| Mapped `plan_review_decision_absent` | Three stored PLAN_READY siblings plus pure allowlist and mixed-row property; no display-string dependency |
| Other NOT_RUN reasons | `test_f5_not_run_needs_explicit_frozen_exclusion` covers every frozen NOT_RUN reason, generic phase-not-reached, unreached Qwen, missing baseline and unknown; `test_f5_phase_stop_requires_matching_phase_and_receipt` covers all six grounding/admission reasons |
| Frozen refusals / optional thinking | `test_f5_frozen_terminal_refusal_requires_matching_disposition`; planner-only PLAN_READY explicitly remains unprocessed |
| Positive controls | All-terminal review-stop run and a fully accounted run containing a scored, sampled reviewed execution both complete; local delivery changes only its own gate |
| Generated states and reasons | `test_f5_accounting_iff_allowlisted_and_delivery_cannot_upgrade`: independent labelled cases, mixed row sets, unknown reasons across outcomes, missing receipts and phase records; iff allowlisted and required phases recorded |
| Partial/malformed delivery gates | Each named gate must be boolean true; missing, false, integer 1 and text `true` do not pass |

### Configuration audit (Attempt 3 delta)

No service/backend/model/provider/device/resource/inference/directory/lifecycle setting changed; those inventory rows are not applicable for the concrete reason given in Configuration impact. Existing deployment profiles remain untouched.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Terminal outcome/reason/stage allowlist | `_row_processed`, `_TERMINAL_STOPS`; validated sealed `RowRecord` | Exact known combinations; missing/unknown/nonterminal fails | Existing frozen WP8 receipts, no operator knob | Every terminal pair in `test_f5_terminal_receipt_allowlist`; generated unknown reasons | safety-bound |
| Optional frozen exclusions | `_FROZEN_STOPS`; `MatrixSlot.disposition/reason_code` from `WP8Settings` | Exact prepare receipt, zero calls, frozen disposition/reason equality | `configs/evaluation/wp8.example.yaml`, unchanged | All frozen skip/refusal reasons, mismatched active disposition, zero receipt | safety-bound |
| Grounding continuation closures | `_GROUND_STOPS`; recorded ground phase | Placement row plus exact recorded reason and prepare receipt | Existing C2 profile and grounding record | All three reasons, missing/mismatched phase evidence | safety-bound |
| Qwen admission closures | `_ADMISSION_STOPS`; recorded Qwen admission | Qwen main row, refused admission, exact reason and prepare receipt | Existing include-mode profile and admission schema | All three refusals; unreached include mode; missing/mismatched phase evidence | safety-bound |
| Accounting conjunction | `_Accounting.complete` | Every row processed and both mandatory phase records present | Frozen run | Mixed-row iff property, missing ground/selection and both positive controls | safety-bound |
| Shared gallery/comparison gates | `_WORK_GATES`, `_work_complete`, `_comparison_complete` | Named accounting/scoring/lifecycle gates, plus delivery for comparison; literal True only | Existing report schema | Missing/false/non-boolean gate cases; real report/packet HTML parity | safety-bound |
| Delivery-only transition | `record_delivery` persisted completeness | Copy work gates unchanged; set delivery only | Existing private delivery profile unchanged | Three Sol siblings after local delivery; terminal positive controls | safety-bound |
| Stage/outcome/reason/gate field spellings | Existing row/report wire identifiers | Existing schemas plus classifier allowlist | Existing generated records | Tracked receipt parsing and named-gate cases | protocol-bound |
| Synthetic jobs, cases, phase records, PNGs and private URL | Test fixtures only | Strict typed receipts; local writes only | Test-owned roots | Focused CPU tests; no provider or publication | test-only |

No retained literal is unclassified or classified `defect`. No hidden material default or new user-controlled value exists.

### Residuals and not_run

- Unchanged-code review miss at `wp8_live.py:1605`-`1665`: **recovered rows stay lifecycle-incomplete; recovered timing is never claimed as measured**. Debit recovery without final watchdog/release evidence is not redesigned here; the whole-run lifecycle gate remains fail-closed.
- All raw PLAN_READY receipts remain unprocessed under the requested invariant, including planning-only rows. No receipt is rewritten into a new terminal status to make accounting pass.
- Unknown future terminal reasons stay unprocessed until explicitly classified. Completion is accounting of real results, not a claim that the run succeeded visually or that all rows generated images.
- GPU/models/providers/network/install, full suite, CI, Linux execution, live quality/performance, actual private publication, commit/push: `not_run` by scope. Linux mypy is static only. No fresh review round or subagent was invoked.
- Previous F4 stage-measurement and F6 reference-width residuals remain unchanged. Integration and release acceptance belong to the PM.

### Checks and handoff

Environment: canonical read-only `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`, Python 3.12.10 on Windows. Interpreter, pip ownership and `image_correction` import origin are asserted by [a3_checks.py](../.tmp/wp8h/reports/a3_checks.py); [a3_pytest.py](../.tmp/wp8h/reports/a3_pytest.py) asserts every child source origin. `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`; `TMP`, `TEMP`, `TMPDIR`, `HYPOTHESIS_STORAGE_DIRECTORY`, Ruff and mypy caches are all under `.tmp/wp8h/scratch`. The pytest plugin resets Hypothesis storage after the repository conftest's default override. Existing `wp8_root` fixtures remove their own `.tmp/tests` roots. Tests ran serially, without xdist, with `-p no:cacheprovider` and a unique basetemp per run/mutant.

| Check | Actual result / cited evidence |
|---|---|
| Focused report/class/CLI compatibility run | 180 passed, 8 failed from the new test helper's missing `max_bytes` argument; all eight corrected cases pass below. [a3-focused.log](../.tmp/wp8h/reports/a3-focused.log), matching XML |
| Final F5 regression run | **76 passed**, 52 unrelated cases deselected, no failure/skip; includes the 14/1/3 siblings, complete review stops, processed reviewed execution, missing phases and lifecycle siblings. [a3-f5-final.log](../.tmp/wp8h/reports/a3-f5-final.log), matching XML |
| Final strengthened Hypothesis property | **2,000 passing examples**, 0 failing, 193 discarded invalid draws, max_examples reached; one passing pytest case. [a3-property.log](../.tmp/wp8h/reports/a3-property.log), matching XML |
| Latest distinct focused results | **200 passed, 0 failed, 0 skipped** across the compatibility run and explicit deltas; not a claim that the first run passed. [a3-check-summary.json](../.tmp/wp8h/reports/a3-check-summary.json), generated by [a3_summary.py](../.tmp/wp8h/reports/a3_summary.py) |
| Ruff / format / Flake8 | Clean on `wp8_report.py` and `test_wp8_review_classes.py`; [a3-ruff.log](../.tmp/wp8h/reports/a3-ruff.log), [a3-format.log](../.tmp/wp8h/reports/a3-format.log), [a3-flake8.log](../.tmp/wp8h/reports/a3-flake8.log) |
| Mypy win32 / linux | Both clean on both changed Python files, after final property strengthening. [a3-mypy-win32.log](../.tmp/wp8h/reports/a3-mypy-win32.log), [a3-mypy-linux.log](../.tmp/wp8h/reports/a3-mypy-linux.log); [a3-static.json](../.tmp/wp8h/reports/a3-static.json) retains commands/status |
| Targeted mutation | **5/5 killed**, exact changed-line mutations; copied-source import asserted. [a3-mutations.json](../.tmp/wp8h/reports/a3-mutations.json), [a3_mutations.py](../.tmp/wp8h/reports/a3_mutations.py), `a3-mutant-M1.log` through `a3-mutant-M5.log` |
| Diff/rules/security | `git diff --check` clean; AGENTS.md and CLAUDE.md unchanged and byte-identical; only report runtime, focused tests and this task file changed. No credentials/models/private images included |
| Cleanup | **207,392,551 logical bytes**, 1,117 files removed; scratch absent, no links traversed, no Python process remains from these runs. Twelve pre-existing `.tmp/tests` trees and earlier reports/reviewer evidence preserved. [a3-cleanup.json](../.tmp/wp8h/reports/a3-cleanup.json), [a3_cleanup.ps1](../.tmp/wp8h/reports/a3_cleanup.ps1) |
| Manifest | Re-frozen after the task record and reports; every changed tracked file plus cited reports included, incoming manifest preserved as `a2-manifest-before-a3.json`. [candidate-manifest.json](../.tmp/wp8h/reports/candidate-manifest.json), [a3_freeze.py](../.tmp/wp8h/reports/a3_freeze.py). Required verifier's final `bad 0` output is reported in chat |

The canonical interpreter ran these exact command forms (full expanded commands in the logs):

```text
python .tmp/wp8h/reports/a3_pytest.py -q -p no:cacheprovider --basetemp=<scratch>/a3-focused --junitxml=<reports>/a3-focused.xml tests/unit/test_wp8_report.py tests/unit/test_wp8_review_classes.py tests/unit/test_wp8_editor_comparison_script.py
python .tmp/wp8h/reports/a3_pytest.py -q -p no:cacheprovider --basetemp=<scratch>/a3-f5-final --junitxml=<reports>/a3-f5-final.xml tests/unit/test_wp8_review_classes.py -k f5 --hypothesis-profile=explore
python .tmp/wp8h/reports/a3_pytest.py -q -p no:cacheprovider --basetemp=<scratch>/a3-property --junitxml=<reports>/a3-property.xml tests/unit/test_wp8_review_classes.py::test_f5_accounting_iff_allowlisted_and_delivery_cannot_upgrade --hypothesis-profile=explore --hypothesis-show-statistics
python -m ruff check src/image_correction/wp8_report.py tests/unit/test_wp8_review_classes.py
python -m ruff format --check src/image_correction/wp8_report.py tests/unit/test_wp8_review_classes.py
python -m flake8 src/image_correction/wp8_report.py tests/unit/test_wp8_review_classes.py
python -m mypy --platform <win32|linux> --explicit-package-bases --follow-imports=silent src/image_correction/wp8_report.py tests/unit/test_wp8_review_classes.py
python .tmp/wp8h/reports/a3_mutations.py
python .tmp/wp8h/reports/a3_freeze.py
D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\pm-scripts\verify_any.py <worktree> .tmp/wp8h/reports/candidate-manifest.json
```

`<scratch>` is `<worktree>/.tmp/wp8h/scratch`; `<reports>` is `<worktree>/.tmp/wp8h/reports`. Mypy also sets `MYPYPATH=<worktree>/src;<worktree>/tests/unit`. The two pytest assertion-rewrite warnings concern the driver's already imported Hypothesis modules; they are retained, not suppressed. No assertion is disabled.

| Mutant | Defect injected into new code | Killing test |
|---|---|---|
| M1 | Accept unknown/nonterminal fallthrough instead of the reason allowlist | Strengthened mixed-row property, with independent per-row assertions |
| M2 | Count stored PLAN_READY as processed | Native 14-row sealed/run/delivery regression |
| M3 | Ignore frozen disposition and reason equality for an optional exclusion | Frozen NOT_RUN tests (six active-row false-completion assertions) |
| M4 | Ignore pending rows in the accounting conjunction | Mixed-row property with mandatory phases present |
| M5 | Set run_accounting true while recording delivery | Reference-row local-delivery regression |

Development evidence is kept separately: `a3-f5-dev.log/.xml` (37 passed, 9 helper failures: nonexistent packet field/sample function), `a3-mypy-*-dev.log` (test annotations and bounded-read signature), `a3-format-dev.log`/`a3-format-write.log` (final formatting invocation). Initial interpreter probing hit PowerShell quote stripping; the file-based driver then asserted the actual interpreter/pip/source. Its first root calculation was one parent too high and failed before creating a directory; corrected to the worktree. No outside write or runtime workaround occurred.

Mutation lesson: initial M1 **survived** a 100-example aggregate-only property because another incomplete row or absent phase could mask its erroneous terminal classification. This was a test weakness, not a waived mutant. The property now asserts each generated row against the independent oracle and also checks accounting with all required phases present, before testing missing phases/delivery. The strengthened property passed 2,000 examples and killed M1; all five final mutants are killed. Preserve [a3-mutant-M1-survived-dev.log](../.tmp/wp8h/reports/a3-mutant-M1-survived-dev.log), [a3-mutations-dev.json](../.tmp/wp8h/reports/a3-mutations-dev.json) and `a3-property-dev.log/.xml` as separate development evidence. Prevention: test conjunction components independently so another failure cannot mask an unsafe acceptance. No source/runtime correction was required by this mutant. Broad or unchanged historical mutation replays remain `not_run`.

Self-review: inspected the complete three-file diff, each acceptance criterion and audit row, actual receipt writers versus allowed reasons, sealed-before-display classification, named gallery/report/delivery parity, unknown/missing state behavior, optional-row exclusions, phase evidence, terminal positive controls, unchanged lifecycle gates, copied-source origin and mutation kills, no new authorization/settings/dependencies, and cleanup. Full commands and actual earlier failures remain distinct from final passes. Intermediate documentation stays in this task file under decision 113.

### Handoff

- **Current status:** F5 redesign is complete and CPU-verified; READY for the PM's disposition, not live/release acceptance. Branch `wp8h-20261003`, HEAD `653c6f3e3f4d4e9898ebf7d2b7700a56a2f4114d`; three tracked files modified, no commit/push.
- **What was already done:** receipt/phase terminal allowlist, authoritative accounting shared by all completion consumers, three Sol regressions, positive controls, sibling sweep, strengthened 2,000-example property, latest 200 passing focused cases, five killed mutants, clean static checks, audit and scratch cleanup.
- **What the next agent must do:** PM verifies the manifest and makes the decision-130 accept/redesign disposition without starting another review round; handle integration documentation/checks and separately authorized live evaluation later. Retain the recovery/timing and conservative PLAN_READY residuals.
- **What must not be repeated:** closed-class edits, unchanged mutants/full-suite replay, another review round, forbidden GPU/network/provider/install/junction/secret work, historical evidence relabelling, commit or push under this assignment.

## Attempt 2 (tier 4, Astra 1)

### Task brief (AGENT_TASK_TEMPLATE)

- **Task name:** WP8 round-1 class repair F1-F7.
- **Responsible role:** implementer, Codex; assigned GPT-6 Astra under decision 135.
- **Task difficulty and assigned model:** high-risk, tier 4, Astra budget 1 of 3.
- **Reasoning effort and reason:** inherited session setting; evidence binding, watchdog and lifecycle require class-wide checks.
- **Preloaded skills:** no applicable installed configuration-audit or handoff skill; repository template used directly.
- **Objective:** implement the PM-triaged seven classes, preserving historical evidence.
- **Current status:** REVIEWING; CPU candidate ready for independent delta review. Base branch `wp8h-20261003`, HEAD `12852d9`, initially clean; no commit or push.
- **What was already done:** read the specification, both round-1 reviews and affected contracts/callers; reproduced paths are converted to tracked regression tests, not repeated as separate probes.
- **Scope and affected files:** WP8 contracts/evaluation/live/runtime/report, editor step telemetry and focused tests; this task record only for intermediate documentation (section 13 lean delivery).
- **Expected output:** repaired CPU candidate, regression/property/mutation evidence and last-written manifest.
- **Acceptance criteria:** F1-F7 class invariants; serial focused tests; 3-8 copied-tree mutants; Ruff, formatting, Flake8 and both mypy platforms; manifest `bad 0`.
- **Constraints and security cautions:** no secrets, GPU, models, network, provider/Gemini calls, installs, SQLite edits, commit or push. Canonical read-only venv; worktree-owned source/scratch, no user site or bytecode.
- **What must not be repeated:** historical evidence relabelling, broad test/mutant replays, root-venv tests in this worktree.

### Configuration impact

No new deployment/model/resource defaults are introduced. Existing `generation.generation_timeout_seconds`, `generation.step_slowdown_factor` and progress/deadline settings (`WP8Settings`, `configs/evaluation/wp8.example.yaml`) must govern final as well as active telemetry. Existing dilation minimum/cap/width configuration remains unchanged; reference-plus-width support remains explicitly unsupported. Decision-37 gates retain configured stage and ratio settings but require stage-specific evidence. New comparison/score-context/calibration-source identities are versioned evidence contracts, not operator knobs. Preservation IDs derive from reviewed plans. Conservative evidence choice: every context requests canonical and final-display views, so no heuristic can misclassify a tiny-detail case as canonical-only; this may request extra inspection for a simple case. It implements section 8's full-view/legibility obligations without claiming that section 8 explicitly prescribes both views for every case. All changed values/invariants have audit rows below.

### Implementation plan and class invariants

1. F1: unify completed-generation validation, retain end duration after teardown, propagate trigger and prevent dependent work.
2. F2: freeze immutable comparison evidence before dispatch; compare canonical semantics/support/source/ordered references/seed across related rows, allowing only explicit N/W reference projection and mask width.
3. F3: freeze reviewed preservation goals and required scales; validate exact coverage at import and reload.
4. F4: use only receipt-bound per-stage measurements; absent evidence keeps gates off. Verification replay remains `not_run`.
5. F5: derive measurement labels and separate accounting/scoring/lifecycle/delivery completeness from actual receipts.
6. F6: inspect defect eligibility before explicit reference-dilation refusal; preserve eligible N selections.
7. F7: resolve contained calibration source bytes/digest/contract/current identity before writing; derive timing values from that source.
8. Run focused regression/property checks, 3-8 isolated changed-line mutants and static gates; self-review, clean owned scratch, freeze manifest last.

### Completion report

The round-1 catalogue is the pre-mortem input; no new Gemini invocation is authorized. Changes implement fail-closed classes, not just the seven individual probes. The first development run exposed an incorrect `FrozenRun.project_root` access; the actual root is `FrozenRun.store.project_root`. The complete sibling sweep corrected all new accesses. No missing environment or safety check was bypassed to make tests pass.

| Class | Fix and invariant | Sibling sweep / tracked evidence |
|---|---|---|
| F1 watchdog finalization | `finalize` and completed snapshots share timing-history validation; stable durable states propagate the trigger. Finished violations become FAILED, cannot enter either acceptance count, and stop dependent execution. `_StepClock` freezes duration at result receipt and retains it in idle and `generation_seconds`. | Finishing/idle/decoding; first/max/tail/absolute violations; missing first/max/tail/start/total/worker; stable job with slow or unavailable telemetry; ordinary active cancellation and explicit cancel probes; retained idle duration. `test_final_watchdog_checks_all_history`, `test_final_watchdog_requires_complete_telemetry`, `test_durable_completion_cannot_bypass_watchdog`, existing live bounds/cancel tests and `test_step_clock_phases_and_intervals`. |
| F2 matched identity | Create-only case/variant comparison plus per-row fork/decision binding before registration/dispatch. Equality covers source, semantic digest and normalized reviewed content, canonical original SAM/protected support, policy, ordered fixture references and seed. N/W may project only assignments; width lives on the bound row. Divergence refuses comparison. Reload re-derives the identity from packet/decision bytes and current frozen fixture. | Shared unit key covers SDXL/FLUX, N/W, cancel and 0/2/4-px rows; no route/width exception to semantic/support equality. Packet/fork/decision hash drift, changed support, and rehashed context checked. `test_comparison_equality_property` (Hypothesis), `test_comparison_revalidates_changed_support_and_packet`, existing live fork/execute and dilation tests. |
| F3 preservation evidence | Required IDs derive from reviewed `preserve_content` with the production support identity convention. Import and reload require exact nonempty coverage and both canonical/final-display views; scalar scores cannot supply absent evidence. | Empty/substituted/partial sets, duplicates (existing schema tests), both image roles, primary and PM, canonical-only/display-only, rehashed context. `test_preservation_coverage_property` (Hypothesis), `test_score_import_and_reload_require_context`, `test_pm_sample_cannot_omit_preservation_evidence`, `test_reload_rederives_preservation_context_despite_rehashed_claim`. |
| F4 stage gates | `StageMeasurement` binds stage/input/attempt count/duration/failure in the row's planning receipt. Gates use only same-stage, same-input pairs. Absent stage evidence keeps the gate off. Whole-job time is never substituted. | Planner/audit, unpaired inputs, missing measurements, slower stage hidden by aggregate timing, fixed failure/regression/ratio settings. `test_aggregate_planning_time_never_enables_a_stage`, `test_audit_gate_uses_audit_time_and_matched_inputs`, existing thinking tests now carry explicit stage measurements. Verification remains `no_verification_replay_seam`. |
| F5 truthful completeness | Family measurement text derives from current generation telemetry. JSON/HTML expose run accounting, scoring, lifecycle and delivery separately; unmatched job begins and failed release block lifecycle. No-image PM sampling is not applicable. | Empty prepare/seal/report, partial active rows, stage-only planning rows, missing grounding/selection, pending candidates, unmatched begins, release failures, private delivery. `test_prepare_seal_report_does_not_claim_measured_or_complete`, `test_active_or_unreleased_work_blocks_lifecycle`, existing report/delivery tests. |
| F6 bounded reference dilation | Evaluate W defect eligibility, then record `reference_dilation_unsupported`; never disguise that eligible cell as `no_eligible_defect`. N selection proceeds independently. | Eligible W alone, eligible W plus N, ungenerated W, absent scores/global edits, non-default defect minimum/cap. `test_reference_dilation_has_truthful_exclusion`, existing selector tests. |
| F7 baseline provenance | Import v2 accepts only source-report path/digest and current profile identity. Resolve contained `runs/` bytes, verify digest and versioned frozen calibration fields, compare current complete timing-identity digest, derive timings/step count, and retain path/digest. Refuse before baseline write. | Missing/outside source, wrong hash/schema/identity/route/source/status, incomplete telemetry identity, nonpositive intervals/bool step count, imported timing injection and duplicate baseline. `test_baseline_import_refuses_unverified_calibration`, `test_baseline_import_retains_verified_source`, existing baseline-import test. |

### Configuration audit (Attempt 2 delta)

No new model, provider, endpoint, device, worker, concurrency, batch, RAM/VRAM, geometry, inference, cache or deployment default is introduced. Existing example/profile values remain authoritative. Empty optional telemetry means **unmeasured**, never a hidden runtime choice. Source-owned constants below are protocol or safety boundaries; test fixture values are test-only.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Absolute final-generation bound | `generation.generation_timeout_seconds` | Existing required finite setting and decision-53 maximum; also applied at finalization | `configs/evaluation/wp8.example.yaml` | `test_non_default_generation_deadline_and_slowdown_factor_apply`; final 901-second refusal | configurable |
| Final first/max/tail slowdown | `generation.step_slowdown_factor` | Existing required bounded factor, consumed for complete history | Same example | Same non-default test; final first/max/tail regressions | configurable |
| Dispatch/poll/cancel/release bounds | Existing resources and selected runtime profile timeouts | Existing validators unchanged; completion does not bypass dispatch bound or cleanup | Same example and frozen route profiles | Existing live bounds, cancel and release tests | configurable |
| End duration and absent telemetry | `WatchdogEvidence.generation_seconds`; `_StepClock` | Nonnegative finite or absent; result timestamp retained in idle; missing required final telemetry triggers | Versioned row/telemetry records, no deployment profile knob | Idle retention and missing-field finalization regressions | protocol-bound |
| Shared comparison identities and layout | `r2-wp8-comparison-shared-v1`, `r2-wp8-comparison-v1`, `r2-wp8-comparison-binding-v1`, `comparisons/` | Shared anchor created exclusively before either variant; sealed row/fork/decision/digest binding, rechecked before debit | Generated run evidence | Changed support/packet/decision, equality property, first-variant race and registration drift tests | protocol-bound |
| Source and semantic/support equality | Reviewed fork/decision and frozen suite | Exact equality; SAM response/candidate/provenance and protected masks/completeness retained; changed content refuses | Frozen suite and reviewed child | F2 property and durable context tests | safety-bound |
| Ordered references and N/W projection | Fixture editor-intent references and decision image order | Exact current descriptor/order binding; only assignment projection allowed across N/W | `sprint4-cases.yaml`; existing reference profiles | Existing reference tests; equality property | configurable |
| Seed equality | Existing case/supplement seeds | Seed is part of immutable comparison identity | Existing WP8 example | Existing per-case non-default seed tests; equality property | configurable |
| Dilation width projection | `dilation.baseline_mask_dilation_px`, `probe_widths`; row key/profile | Only width projects; support/content must stay equal | Existing example 0/2/4-px profiles | Existing profile/decision/dilation tests | configurable |
| Preservation ID derivation | Reviewed plan `preserve_content` | Same `preserve-` plus 24 hex-character hash convention as production support assembly | Reviewed child evidence, no invented goal | Coverage property, import/reload/context regressions | protocol-bound |
| Mandatory goal coverage and inspection views | Frozen comparison goal IDs and `required_inspection_scales` | Exact nonempty goal set; both views explicitly frozen as the conservative evidence choice described above | Frozen comparison context | Empty/substituted/partial property, primary/PM and both-role scale failures | safety-bound |
| Stage observations | `PlanningEvidence.stage_measurements` | Unique stage; SHA-256 input, positive finite duration, strict attempt count 1..65536 and failure flag; absent tuple is unmeasured | Receipt contract; production currently exports no stage measurements | Aggregate-only and mismatched-input failures; explicit stage tests | protocol-bound |
| Decision-37 gate thresholds | `thinking.min_fixed_failures`, `max_regressions`, `max_time_ratio` | Existing settings consumed only with complete stage pairs | Existing example | `test_non_default_fixed_failure_minimum_keeps_a_single_fix_off` (ratio 1.5/minimum 2), regression and 10x stage tests | configurable |
| Completeness/measurement labels | Receipt-derived report fields | Active work, missing stage receipts and unverified lifecycle cannot become complete; delivery needs separate receipt | Report/packet/delivery contracts | Empty/partial report and active/release tests | safety-bound |
| Reference-dilation limitation | Existing defect minimum and subset cap | W eligibility is checked, unsupported width capability explicit; N not masked | Existing example; no reference-width profiles added | Eligible W only/W+N and non-default minimum/cap | configurable |
| Calibration source contract and bounds | `r2-wp8-step-baseline-import-v2`; contained source path/digest | Strict keys/schema; matching calibration identity/positive timing; bounded 65536-byte parser; no caller timing override | Generated calibration record under `runs/`; no deployment default | Missing/hash/schema/identity/route/timing failures and source retention | protocol-bound |
| Calibration containment and immutable provenance | Source `runs/` reference and SHA-256 | Existing resolved containment; unresolved or changed bytes refuse before baseline write | Run-local report | Missing source/digest tests; existing project path tests | safety-bound |

### Checks and execution record

Environment: canonical `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`; `PYTHONPATH=<worktree>\src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `TMP`, `TEMP`, `TMPDIR`, `HYPOTHESIS_STORAGE_DIRECTORY`, Ruff and mypy caches under `.tmp/wp8h/a2-scratch/`. Interpreter, pip and package import origin were asserted. Pytest is serial, `-p no:cacheprovider`, unique `--basetemp`; no `-n` used.

The repository conftest explicitly overrides Hypothesis's home and creates `project_tmp` under `.tmp/tests`, regardless of these environment variables. Attempt-owned side files are included in cleanup; pre-existing scratch is preserved. Copied-tree mutants contain their own conftest and side directories inside the attempt scratch.

Development checks remain development evidence: first focused run 375 passed/63 failed (61 root-attribute errors plus two updated watchdog expectations); targeted correction run 46 passed/2 old-expectation failures. Both classes of setup/assertion errors were corrected; these results are not represented as final passes. Strict typing of the changed test files also required fixture annotations and labelled-double casts; no mypy errors were suppressed globally.

Small development diagnostics are retained as `a2-focused-1.log/.xml`, `a2-delta-2.log/.xml` and `a2-mypy-dev*.log` under [the report directory](../.tmp/wp8h/reports/), separately from final evidence.

Final evidence is [a2-check-summary.json](../.tmp/wp8h/reports/a2-check-summary.json). No single red run is relabelled green: 629 passed/4 failed in the 633-case focused run; the four report fixture/expectation corrections passed their 4-case delta; the late shared-anchor/pre-debit check passed its 54-case delta, including two new cases. The latest result for each distinct case is **635 passed, 0 failed, 0 skipped**. The last report-test change was a type annotation only; the last source change was a comment clarifying the conservative inspection choice.

| Check | Actual result and retained report |
|---|---|
| Canonical interpreter, pip and worktree import origin | Confirmed; Python 3.12.10, Windows. Package versions are in `a2-check-summary.json`. |
| Serial focused CPU tests, 11 files | 629 passed/4 failed, then 4/4 corrected cases passed; `a2-final-focused.log/.xml`, `a2-report-delta.log/.xml`. Those failures were three obsolete completeness assertions and a test helper needing to reload Qwen's newly admitted profiles. |
| F2 final sibling sweep | 54 passed; `a2-anchor-delta.log/.xml`. Shared create-only case anchor closes concurrent N/W first creation; current packet/decision/context are checked again immediately before debit. |
| Focused aggregate | 635 distinct cases passed after the deltas; no unresolved failure or skip. Source/editor/watchdog, report/CLI, telemetry consumers and exact evidence scopes covered. |
| Ruff, Ruff formatting, Flake8 | Clean on all 13 changed Python files; `a2-ruff.log`, `a2-format.log`, `a2-flake8.log`. |
| Strict mypy, win32 and linux | Clean on all 13 changed Python files; `a2-mypy-win32.log`, `a2-mypy-linux.log`. Explicit targets, `--explicit-package-bases --follow-imports=silent`, `MYPYPATH=<worktree>/src;<worktree>/tests/unit`; unchanged imported modules are outside this delta gate. |
| Copied-tree mutation | **8/8 killed**, serial, focused tests only, imported copy asserted in each subprocess; `a2-mutations.json`, `a2-mutant-M1.log` through `a2-mutant-M8.log`; runners `a2_mutations.py`, `a2_mutant_M8.py`. |
| Diff/rules | `git diff --check` clean; AGENTS.md/CLAUDE.md unchanged and byte-identical. No credentials, models or private images added. |
| Cleanup/lifecycle | **195,799,631 logical bytes reclaimed**, 789 files, no links traversed; `.tmp/wp8h/a2-scratch` and attempt-owned fixture/Hypothesis side trees removed. Twelve pre-existing `.tmp/tests` entries preserved, along with historical reports/reviews. No Python process left. See `a2-cleanup.json` and `a2_cleanup.ps1`. |
| Manifest | `.tmp/wp8h/reports/candidate-manifest.json` is frozen after this handoff and all report writes. The incoming manifest's exact bytes are preserved as `a1-manifest-before-a2.json`. The final console result from the required `verify_any.py` is reported in chat. |

Actual test command (canonical interpreter and environment above):

```text
python -m pytest -q -p no:cacheprovider --basetemp=.tmp/wp8h/a2-scratch/pytest-final tests/unit/test_editor_step_telemetry.py tests/unit/test_wp8_contracts.py tests/unit/test_wp8_evaluation.py tests/unit/test_wp8_live_runtime.py tests/unit/test_wp8_live.py tests/unit/test_wp8_report.py tests/unit/test_wp8_review_classes.py tests/unit/test_wp8_live_io.py tests/unit/test_wp8_live_process.py tests/unit/test_wp8_editor_comparison_script.py tests/unit/test_evidence_hash_scopes.py --junitxml=.tmp/wp8h/reports/a2-final-focused.xml
```

The report delta used the same flags and `pytest-report-delta` basetemp, selecting only `test_defer_mode_gallery_has_three_columns_scores_sample_and_versions`, `test_include_mode_three_editor_gallery_shows_only_this_runs_qwen_results`, `test_refused_qwen_admission_renders_not_run_and_the_two_editor_label`, and `test_adjudication_needs_both_bound_scores_and_a_disagreement`. The anchor delta used `pytest-anchor-delta`, `test_wp8_review_classes.py`, `test_wp8_live.py::test_execute_debits_dispatches_watches_and_calibrates_once` and `test_wp8_evaluation.py::test_dilation_selection_freezes_a_ranked_subset_after_the_baseline`.

Static commands: `python -m ruff check <13 files>`, `python -m ruff format --check <13 files>`, `python -m flake8 <13 files>`, `python -m mypy --platform <win32|linux> --explicit-package-bases --follow-imports=silent <13 files>`. The file list is `git diff --name-only -- '*.py'` plus the new `tests/unit/test_wp8_review_classes.py`. No installs or source-wide type suppression were used.

| Mutant | Changed-line defect | Killing focused test |
|---|---|---|
| M1 | Skip historical step comparison | `test_final_watchdog_checks_all_history` |
| M2 | Ignore comparison inequality | `test_comparison_equality_property` |
| M3 | Accept preservation subsets instead of exact coverage | `test_preservation_coverage_property` |
| M4 | Substitute aggregate planning time for stage measurement | `test_aggregate_planning_time_never_enables_a_stage` |
| M5 | Force run accounting complete | `test_prepare_seal_report_does_not_claim_measured_or_complete` |
| M6 | Hide reference-width incapability behind old exclusion | `test_reference_dilation_has_truthful_exclusion` |
| M7 | Skip source-report digest verification | `test_baseline_import_binds_the_route_identity_and_refuses_incomplete_values` |
| M8 | Remove shared-anchor equality at freeze/reload | `test_first_variant_must_match_the_shared_anchor` |

M1-M7 retain their actual earlier source hashes. After the late F2 sibling fix, their targeted lines were unchanged, so broad replay is `not_run` under decision 110; M8 covers the newly changed guards. No historical mutant evidence was rebound to the final file hash. The final manifest binds current files and these separate evidence records.

Self-review covered all seven classes, source/semantic/reference/support provenance, exact preservation coverage and scale obligations, absent and contradictory telemetry, stage input matching, empty/partial report claims, create-only storage, the N/W first-writer race, registration-to-debit drift, containment, budgets, lifecycle, configuration literals, test doubles and docs. The cleanup helper first stopped before deletion because of a reserved PowerShell variable name; it was renamed before the successful cleanup. Prevention: task-prefixed shell names and target validation before deletion. No parent environment or protected files were changed.

### Residuals and not_run

- **F4:** verification replay/measurement is not implemented in this attempt, `not_run: no_verification_replay_seam`. Production planner/audit receipts currently lack per-stage export too; their gates remain off until actual stage measurements exist. Typed CPU stage records are not live measurements.
- **F6 / plan section 5:** reference-plus-width profiles and execution remain unsupported; eligible W cells explicitly say `reference_dilation_unsupported`. No missing reference experiment is credited as a passing experiment.
- Fresh independent delta reviews and PM final integration acceptance remain pending. Gemini is explicitly forbidden in this assignment; no reviewer was invoked by the implementer.
- GPU/models/providers/network/Gemini/install, full suite, CI, Linux runtime, live quality/performance, private artifact delivery, commit and push: `not_run` by scope. `--platform linux` is static typing only.
- Root-venv tests: no test in `test_editor_process.py`, `test_flux2_private_http.py` or `test_cli.py` was edited in Attempt 2. PM must trial-merge and run the root-venv tests, including Attempt 1's `test_editor_progress_before_ready_is_a_protocol_error` and `test_editor_progress_frames_drive_live_step_telemetry`; the underlying `editor_process.py` changed here. Worktree validation uses the CPU step-clock/telemetry module tests.

### Handoff

- **Current status:** REVIEWING; CPU candidate ready for independent review, not live/release acceptance. Branch `wp8h-20261003`, HEAD `12852d9`, uncommitted.
- **What was already done:** F1-F7 class repairs, final F2 concurrency/drift sweep, configuration audit, 635 passing distinct focused cases, 8 killed mutants, clean static gates and owned-scratch cleanup. Historical evidence remains separate.
- **What the next agent must do:** verify the final manifest, review the delta with the PM's required fresh reviewers, then trial-merge/root-venv checks. Keep F4 verification and F6 reference-width residuals explicit; obtain actual live/quality/delivery evidence separately.
- **What must not be repeated:** unchanged mutant/full-suite replays, forbidden GPU/network/provider/Gemini/install work in this assignment, root-venv tests in a worktree, secret access, historical relabelling, commit or push.

## Task brief

- **Task name:** R2-P7 WP8 harness.
- **Responsible role:** Developer / AI Engineer.
- **Task difficulty and assigned model:** hard and high-risk (it changes the reviewed-plan registration and trusted reference forwarding in evidence-hashed shared code, W2). Tier 3 start. Claude Code, Opus 5.5 (`claude-opus-5-5`), definition `.claude/agents/opus-implementer-xhigh.md`, attempt 1 of 4.
- **Reasoning effort and reason:** xhigh, because a mistake in the operator packet or the reference forwarding can silently stale qualified routes or grant authority the review did not give.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Reviews:** a fresh Sol 6.1 and a fresh Opus 5.5 (high-risk: authorization and evidence binding).
- **Objective:** implement the accepted WP8 plan, `tasks/R2_P7_WP8_PLAN.md` (attempt 2, delta review READY: `WP8_PLAN_REVIEW2_SOL61.md`), work items W1-W6 of its section 11, so the PM can run WP8 live in the final GPU batch (decision 122: code first, GPU once at the end).
- **Current status:** the plan is accepted. No WP8 code exists. C2 missing-object placement (V08) is in a separate worktree (`.tmp/worktrees/c2-20261002`, tier-4 attempt under delta review); it is not merged.
- **What was already done:** the WP8 plan, its two reviews, the B3/WP8 prerequisite inventory (`tasks/R2_B3_WP8_PREREQUISITES.md`) and the accepted A01/A03/A08 decision-76/78 fixes.
- **User decisions that bind this task:** 125 (WP8 excludes Qwen-Image-2.1 this time; `qwen_mode: defer_stale`; Qwen rows `not_run`; later inclusion by configuration only), 126 (kept-host exemption: only the anchor host, relation on/in, IoU >= 0.9, still counted toward occlusion; every other kept item zero overlap), 127 (the final batch may run unattended; if C2 ends BLOCKED, WP8 still runs with C02/C05 recorded `review` or `unsupported` and `approved_scope` never enabled). Plus the decisions cited in the plan (30, 37, 46, 49, 53, 66, 69, 71, 72, 73, 77, 79, 90, 121, 122, 124b).
- **Scope and affected files:** exactly the plan's section 11 table (W1-W6), section 5 (phases, interfaces, the mandatory trusted integration packet, calls and fairness, the dilation stratum), section 6 (manifest and failure handling), section 7 (C2 gate), section 8 (rubric and scoring), section 9 (gallery), section 10 (resources and watchdog), and the evidence closures listed in section 11.
- **C2 dependency:** implement W1-W3, W5 and W6 first. For W4, implement the C2-BLOCKED branch fully and code the accepted-C2 branch against the V08 interfaces visible read-only in `.tmp/worktrees/c2-20261002` (`placement_planning`, `PLACEMENT_REFINE_V08`, `scene_objects`). The PM merges an accepted C2 into main and then into this branch, and messages you when that happens; then finish the accepted-C2 tests. If C2 ends BLOCKED, the BLOCKED branch is the delivered behaviour.
- **Expected output:** the modules, script entry point, evaluation profile and rubric examples, fixture change (decision 71: C01 and C13 `send_to_editor: true`, C08 stays false), tests, evidence-scope updates, and the completion record in this file.
- **Acceptance criteria:** every focused acceptance test in the plan's section 11 table; the plan's section 13 runtime acceptance list as far as CPU work can prove it; up to 10 targeted copied-tree mutants from the plan's target families (at most 2 workers, focused tests only, import origin asserted); ruff, ruff format --check, flake8 and mypy (`--platform win32` and `--platform linux`) clean on the changed files once on the final candidate; the evidence-scope tests and the delta evidence-checker/composition tests pass; the frozen manifest at `<worktree>/.tmp/wp8h/reports/candidate-manifest.json` as `{"base", "branch", "entries": {path: sha256}}`.
- **Constraints and security cautions:**
  - No GPU, models, network, providers, Gemini or installs; no private image bytes; tiny synthetic fixtures only.
  - Never open the project `.secrets/`; credentials stay opaque paths; no hashing of credentials.
  - Never edit SQLite rows or inject a success-shaped review bundle; new state transitions are typed and create-only through the store/runtime API.
  - Do not relabel historical evidence or rebind stale reports. Derive evidence-closure changes from the changed-file intersections.
  - Never run the full suite in the worktree; serial focused tests; at most 2 pytest workers for mutants.
  - No commit or push. Delete your scratch under `.tmp/` before handoff, keeping only cited reports; never recurse through junctions. Stop every process you start.
- **What must not be repeated:** the WP8 plan and its reviews; the prerequisite inventory; Qwen editor execution or requalification; reference-audit activation; feathering in place of the 2/4-px dilation; broad host exemptions; `approved_scope` with C2 BLOCKED; the accepted C2 fixes.

### Configuration impact

The full inventory is the plan's section 12 table and its "explicit evaluation-profile proposals" paragraph; it is part of this brief. Summary of the settings and their sources of truth:

- **New `WP8Settings`** (strict, required fields, no material source defaults) in `src/image_correction/wp8_contracts.py`, with the example `configs/evaluation/wp8.example.yaml` and the rubric `configs/evaluation/wp8-rubric.yaml`: case set and variants, `qwen_mode`, routes and their runtime/reference profiles, run root and output names, scratch root, `max_resident_heavy_models`, RAM admission, cool-down, resource wait and poll, progress poll, cancel-release deadline and tolerances, seeds, `quality_generations_per_row`, generation invocation ceilings (48, or 44 with C2 BLOCKED) and per-phase caps, VLM logical sheet, generation watchdog (900 s, 3x slowdown), dilation baseline, widths, subset cap, defect minimum and order, feather 0, rubric thresholds, scorer identities, PM sample fraction and seed, manifest/row/score/report byte limits, `max_rows`, review text limit, asset formats and private delivery mode.
- **Existing runtime profiles** stay the source of truth for model/provider/runtime identities, endpoints/TLS/keys, paths and stores, GPU topology and leases, geometry and canvas, inference settings, deadlines, placement settings, preservation and composite settings, and thinking settings (`config.load_runtime_settings`). The harness reads them; it does not duplicate them as overrides.
- **Fixture:** `configs/evaluation/sprint4-cases.yaml` C01 and C13 `send_to_editor: true`.
- Every new field gets an example value and a consumed non-default override or a precise failure test. The completion record expands the grouped rows into one row per operational value, with the literal class.

## Progress log (attempt 1, resumable)

Updated by the implementer after each milestone so a stalled stream can resume here.

- 2026-10-03 resume 3: the editor step-telemetry snapshot (`editor_process.EditorStepTelemetry`, `_StepClock`, `EditorProcessAdapter.step_telemetry`, `editor_progress.py`, service `GET /v1/step-telemetry`) is complete; `tests/unit/test_editor_step_telemetry.py` 25 passed (unit). Done before this resume: W1 contracts/example/rubric/fixture flags, W2 reviewed fork and lineage, W3 freeze/receipts/dilation/debits/seal in `wp8_evaluation.py`, W4 C2 grounding gate (`wp8_grounding.py`), decision-131 Qwen phase admission.
- 2026-10-03 resume 4: written `src/image_correction/wp8_live_io.py` (loopback HTTP client, multipart encoder, submission envelope round trip, strict job-receipt, error, telemetry and operator-output parsers, protocol-bound live reason codes; int narrowing without type ignores) and `src/image_correction/wp8_live_runtime.py` (decision-53 watchdog, baseline identity/claim/result, resource admission and release, runtime budget, durable-store scan, owned service session). Not yet tested.
- 2026-10-03 resume 5: `tests/unit/test_wp8_live_io.py` (102 passed: server multipart reader round trip property, envelope round trip, parity constants, strict receipt/telemetry/operator parsers with property tests, loopback client bounds) and `tests/unit/test_wp8_live_runtime.py` (53 passed: watchdog rule table and allowlist property, baselines, admission/release, budget, durable-store scan, owned-service session lifecycle). The loopback client also maps `httpx.StreamError` to a transport error.
- 2026-10-03 resume 6: written `src/image_correction/wp8_live_process.py` (owned project-Python children in a Windows Job or Linux guardian with create-only logs and retained unverified owners, the four-service launcher with post-readiness ownership check, the bounded operator CLI runner, loopback port probe, NVIDIA/host inventory probe, read-only durable store reader, system clock); `wp8_live_io.py` gained `owned_service_unverified` and `owned_service_launch_failed`. ruff and mypy clean on the module; tests pending.
- 2026-10-03 resume 7: written `src/image_correction/wp8_live.py` (phases plan, fork, execute with debit-before-dispatch and decision-53 watchdog, candidate-review with no re-POST recovery, ground gate, baseline import, phase-stop records) and `production_route_facts`/`production_context` in `wp8_live_process.py`; ruff, format and mypy --strict clean on both. Tests pending (`tests/unit/test_wp8_live.py`).
- 2026-10-03 resume 8: `tests/unit/test_wp8_live.py` 37 passed (unit; labelled in-memory correction-serve/telemetry/store double `Sim`, operator, launcher, port, resource and clock doubles; two Hypothesis allowlist properties). Fixes found by these tests: the ground record nests the gate (`{"freeze_sha256", "gate"}`; the gate's own `schema_version` collided with the phase identity), grounding contract errors map to `WP8EvaluationError`, and a baseline import refuses incomplete timing before writing.
- 2026-10-03 resume 9: `tests/unit/test_wp8_live_process.py` 11 passed (unit; labelled process, Job, guardian, service-info and inventory doubles; a test-owned `.venv` layout that is never executed): proven-only teardown with retained owners, the Windows leader-timeout path, unsupported-platform launch closing its create-only log, bounded log numbering, allowlisted argv (configs-only profile, runs-only operator input), credential-free project-local child environment, bounded operator output, timeout/unverified/no-pipe operator stops, post-readiness ownership (PID and origin), port and inventory adapters, fail-closed route facts and a profile changed after the freeze. No source change was needed.
- 2026-10-03 resume 10: configurable gallery column headings `delivery.column_labels` (one per configured editor family, distinct, printable ASCII; example: SDXL / FLUX.2 Klein / Qwen-Image-2.1 (1536x1024); four invalid-profile rows, `test_wp8_contracts.py` 144 passed). Written `src/image_correction/wp8_report.py` (strict score/adjudication import bound to run, candidate digest, rubric, exact scorer identity and mandatory requirement IDs; frozen PM sample of best/worst cases plus a seeded `ceil(fraction x remaining)` draw; create-only versioned `reports/vNNN/` gallery, private artifact packet with hashed assets and `report.json`; three columns from `column_labels`, Qwen cells only from this run's receipts, manifest `delivery_label`; decision-37 thinking gate; private claude.ai delivery receipt) and `scripts/wp8_editor_comparison.py` (13 commands, one JSON line, exit 0/1/2, import-origin and project-root checks, real evidence checker over both checker scripts). ruff, format, flake8 and mypy --strict clean on both. Tests pending (`tests/unit/test_wp8_report.py`, `tests/unit/test_wp8_editor_comparison_script.py`).
- 2026-10-03 resume 11: `tests/unit/test_wp8_report.py` 45 passed (unit; defer-mode three-column flow with sample, adjudication and v001-v003 create-only regeneration; include-mode three-editor; refused and unreached Qwen; C2-BLOCKED C02/C05 with the ground gate; 11 invalid artifact URLs; packet re-verification; 12 unbound score records; envelope, bounds, adjudication, sample, dilation, thinking-gate, layout, tamper and theme cases). Self-review fixes: the thinking gate counts not_run thinking rows as blockers (fail-closed), the PM sample must bind emitted images, a ground record never enables `approved_scope`, delivery re-verifies every packet file. `tests/unit/test_wp8_editor_comparison_script.py` 22 passed (unit; usage-error protocol, project-root and unpatched origin checks, a child process, prepare fixture refusal with the real sibling checkers, every live command refused on an unverified freeze before any service, the defer-mode CLI flow, include-mode admit-qwen through the real checkers refusing missing evidence, evidence-checker failure classes and bounds, sibling loader, create-only log directory). Script fixes: every command reports project-relative record paths with their digests; a missing sibling checker is a usage error.
- 2026-10-03 resume 12: plan section 9 rewritten for decisions 131/132 (versioned reports, three columns, Qwen reasons, the two-editor label only when Qwen did not run, `approved_scope` only in dev after V08, private delivery receipt). W6 closures: `editor_progress.py` and `reviewed_plan_lineage.py` added to the top evidence scopes of `qwen21_qualification.py`, `flux2_private_http.py`, `images_edit_served_evidence.py` and `gemini_reference_smoke.py` (`test_evidence_hash_scopes.py` 53 passed). Lint/format/mypy fixes on five files (formatting only in `editor_process.py`), one mypy narrowing in `correction_review_operator._child_request`. Mutants M01-M10: all killed after `test_runtime_refuses_every_fork_binding_it_owns` (the M10 sibling sweep, 10 cases). Configuration audit: added the missing non-default override tests (live poll/stop/operator bounds and review text bound, cancel-probe delay and release poll, resource poll and release tolerances, inventory probe timeout through `production_context`, PM sample fraction and gallery name, fixed-failure minimum, defect minimum, manifest bound) and two literal failure rows (`defect_order`, supplement seed set).
- 2026-10-03 resume 13: self-review fix: `SuiteSettings` now refuses a `supplement_policy` that omits any `CorrectionPolicy` field (hidden source defaults). PM-authorized checkpoint commit `a8bb4b4` (scoped paths, no push), then `git merge main` (merge `333184e`, main `e5d7119` with C2 and C2R; no conflicts). Accepted-C2 W4 against the real merged V08 code: the `MAIN_C2` skip markers are removed (the merged code is now required); `test_wp8_grounding.py` drives the real `QwenAuditService` and `RequirementAuditCoordinator` under `wp8_policy` (doubles: C2's `ScriptedTransport` and a trusted-ledger planner) and feeds the serialized gate outcome through `placement_codes_from_evidence` and `evaluate_gate`; `test_wp8_live.py` runs the accepted ground phase on the tracked example with that real evidence (cases `unreachable`, `c2_grounding_gate_not_passed`, four continuation rows closed, `approved_scope_enabled` false). Merge-integration finding (identity binding class): `planning_identity` did not cover the merged `placement_planning` block, which decides the shared audit's placement call and codes; it is now digested, with three refusal cases (null, disabled, changed bound) and mutant M11 (killed).
- 2026-10-03 resume 14: audit-gap override tests (rubric thresholds, native cancel-probe case, suite and supplement fixture path and digest binding, supplement case list, rubric path/digest/validity, scorer identity, route-profile path rows, distinct per-key case and supplement seeds). Final serial focused run on the merged bytes (31 files), delta rerun, lint and mypy (results in the checks table). Completion record, row-by-row audit, manifest freeze, cleanup.

## Completion report

Attempt 1, Claude Code, Opus 5.5 (`claude-opus-5-5`), definition `.claude/agents/opus-implementer-xhigh.md`, effort xhigh as assigned. Branch `wp8h-20261003`: PM-authorized checkpoint commit `a8bb4b4`, then `git merge main` (merge commit `333184e`, main `e5d7119` with C2 and C2R; no conflicts). No push. The work after the merge is uncommitted.

### Result

W1-W6 of `tasks/R2_P7_WP8_PLAN.md` section 11 are implemented, with no stubs and no GPU, model, provider, network or Gemini use. The accepted-C2 branch of W4 is tested against the merged V08 code.

- **W1 contracts.** `wp8_contracts.py`: the strict `WP8Settings` profile has every field required and no material source defaults. Also the rubric, row keys, matrix expansion (main, linked strata, cancel probes and the call sheet), the generation ledger, score records and outcome mapping. Supporting files: `configs/evaluation/wp8.example.yaml`, `configs/evaluation/wp8-rubric.yaml`, and the decision-71 fixture flags (C01/C13 `send_to_editor: true`, C08 false).
- **W2 reviewed fork.** `reviewed_plan_lineage.py` and the `correction_runtime.py` fork import: create-only and typed, lineage-bound to the parent evidence, the plan and the references. In `correction_review_operator.py`: the v2 review decision with reference locators, the fork packet and `fork_reviewed_child`. In `cli.py`: `correction-fork`. In `evaluation_replay.py` and `evaluation_cases.py`: plan sources and fixture flags.
- **W3 offline run.** `wp8_evaluation.py`: the freeze with create-only run root, owner and derived profiles, plus the shared planning units and the planning identity. Also receipts, debit-before-dispatch, dilation selection, the family seal, decision-131 Qwen admission and the seal.
- **W4 C2 gate.** `wp8_grounding.py` is pure. Under BLOCKED it records `not_passed`/`c2_blocked_no_continuation`. Under accepted V08 with the review-required initial phase, each case is `unreachable` with its real `placement_not_permitted` evidence. The gate records `c2_grounding_gate_not_passed`, `approved_scope` is never enabled, and continuations need a separate freeze.
- **W5 live harness.**
  - `wp8_live_io.py`: loopback client, multipart and strict parsers.
  - `wp8_live_runtime.py`: decision-53 watchdog, baselines, resource admission and release, budget, owned-service session.
  - `wp8_live_process.py`: owned children in a Windows Job or Linux guardian, launcher, operator CLI, probes.
  - `wp8_live.py`: plan, fork, execute, candidate-review, ground, baseline import and phase stop.
  - Editor step telemetry: `editor_progress.py`, `editor_process.py`, `editor_worker*.py`, `editor_service.py` `GET /v1/step-telemetry`, and the SDXL, FLUX and Qwen step callbacks.
- **W6 report and delivery.**
  - `wp8_report.py`: score and adjudication import, PM sample, create-only versioned `reports/vNNN/` gallery with three columns, private artifact packet, decision-37 thinking gate and private delivery receipt.
  - `scripts/wp8_editor_comparison.py`: 13 commands, one JSON line each.
  - Evidence-scope closures: `editor_progress.py` and `reviewed_plan_lineage.py` in the four checker scopes.
- **Gallery (decisions 131/132).**
  - Three measured columns.
  - The Qwen column shows only this run's include-phase receipts, or the truthful `stale_evidence_decision_121`, `requalification_failed` or `phase_not_reached`.
  - Regeneration is versioned and create-only.
  - The two-editor label appears only when Qwen did not run.
  - C02/C05 show their real outcome.
  - `approved_scope` is dev-only after V08.
- **Defaults kept:** decision 131 include mode stays gated, `defer_stale` stays the example default, and a Qwen failure is `not_run: requalification_failed`.

### Accepted-C2 integration after the merge (this resume)

- **Merged code required.** The `MAIN_C2` skip markers are removed, so the merged V08 code is now mandatory. `test_protocol_copies_equal_the_merged_c2_code` and `test_main_accepted_c2_example_freezes_without_a_double` run without doubles.
- **Real chain test.** `test_real_v08_review_evidence_makes_the_accepted_gate_unreachable` runs the real `QwenAuditService` (observation-first, `configs/dev.yaml` placement limits) and the real `RequirementAuditCoordinator` under `wp8_policy`.
  - Doubles: C2's labelled `ScriptedTransport` and a trusted-ledger planner.
  - Result: two Qwen calls and no placement call. The evidence is `outcome.model_dump_json()` (the runtime's own serialization, pinned by `test_planning_evidence_is_the_serialized_gate_outcome`). It reaches the gate's `unreachable` result.
- **Grouping test.** `test_the_wp8_policy_stops_v08_grouping_before_any_placement_call` shows that both case approvals become `NOT_PERMITTED` under `wp8_policy`. A positive control confirms that `approved_scope` alone would group.
- **Accepted ground phase.** `test_accepted_ground_phase_reads_real_v08_evidence_and_closes_continuations` uses the tracked example (accepted C2), the real code revision, and the SDXL route profile's placement limits and per-case submitted policy.
  - Result: C02/C05 are `unreachable` with `placement_not_permitted` and the gate is `c2_grounding_gate_not_passed`.
  - Four continuation rows are closed, and `approved_scope_enabled` is false.
- **Merge-integration finding.** Class: identity binding. Root cause: `planning_identity` did not digest the merged `placement_planning` block, which decides the shared audit's placement call and codes (`placement_not_configured` versus `placement_not_permitted`). It is now digested.
  - Sibling sweep: of the 17 `RuntimeSettings` fields, `placement_planning` is the only one the merge added. Refusal cases: null, disabled, and a changed bound, plus the vision alias. Mutant M11 is killed.

### Bug-class invariants and sibling sweeps (decision 130)

| Class | Fail-closed invariant (allowlist) | Tracked tests / properties | Sibling sweep |
|---|---|---|---|
| Identity and binding | A fork, child or score is accepted only when every bound field equals the frozen parent, lineage, candidate, rubric and scorer | `test_runtime_refuses_every_fork_binding_it_owns` (10 bindings), `test_score_import_refuses_an_unbound_record_and_writes_nothing` (12), `test_lineage_semantics_refuse_relabelled_or_unbound_forks` | M10 sweep over each runtime-owned lineage field; score sweep over run, row, candidate, rubric, scorer, sample, requirement set; planning identity sweep (vision, placement null/disabled/changed) |
| Authorization and permission | `approved_scope` is never enabled by the harness; WP8 policy is cloud-off and review-required; Qwen runs only after the family seal with fresh evidence | `test_a_full_pass_still_never_enables_approved_scope`, `test_the_wp8_policy_stops_v08_grouping_before_any_placement_call`, `test_include_mode_freezes_only_base_profiles_and_defers_qwen_rows`, `test_admit_qwen_runs_the_real_evidence_checkers_and_records_a_refusal` | supplement policy (cloud, approval, omitted field), case policy (approved_scope and review_required), M02, M05, M09 |
| Geometry (decision 126) | Only the IoU >= 0.9 anchor host of on/in is exempt and still counts toward occlusion | Hypothesis: `test_union_area_matches_inclusion_exclusion`, `test_union_area_is_bounded_and_monotone`, `test_kept_criterion_fails_whenever_a_non_host_object_is_touched` | ambiguous anchors, other relations, non-host touches, M08 |
| Parsers and protocol | Strict bounded JSON/YAML, duplicate keys, anchors and aliases refused; unknown `placement_` codes are drift | Hypothesis properties in `test_wp8_live_io.py` (3), `test_wp8_live.py` (2), `test_wp8_live_runtime.py` (1); parser tables in each file | receipt, telemetry, operator output, multipart, envelope, grounding inputs |
| Concurrency and lifecycle | Owned children only; teardown proven or owners retained; debit before dispatch; one debit per row | `test_wp8_live_process.py` (12), `test_generation_ledger_is_contiguous_single_debit_and_bounded`, `test_watchdog_triggers_on_each_rule` | leader timeout, unverified owner, port in use, M06, M07 |
| Failure paths | Every refusal writes nothing or a typed stop record | refusal tests assert no run root or no receipt | freeze, score import, ground gate, delivery (M04) |

### Checks

The final serial focused run, lint and type checks ran once on the merged bytes (details below; counts in the table).

| Check | Result |
|---|---|
| Final focused run, 31 files serial (`.tmp/wp8h/reports/final-focused.log`, `final-focused.xml`) | 1457 passed, 7 skipped, 17 failed. All 17 failures are the documented root-venv environment class (LESSONS_LEARNED "R2 WP9-A commit check"): `ProjectPathError: Required project path does not exist.` for `<worktree>/.venv` at `paths.py:103`. Affected: 15 in `test_editor_process.py`, 1 in `test_flux2_private_http.py` (`test_windows_venv_launcher_and_real_child_share_the_owned_job`), 1 in `test_cli.py` (`test_doctor_reports_project_environment_without_checking_secret_values`). Skips: FLUX tokenizer (1) and Qwen processor (4) fixtures absent, Linux procfs (1), WP12-B2b runs absent (1). |
| Delta rerun after the final run started: audit tests added to `test_wp8_contracts.py`, `test_wp8_evaluation.py`, `test_wp8_report.py` (`.tmp/wp8h/reports/delta-focused.xml`) | 271 passed. Afterwards `test_each_configured_seed_reaches_only_its_own_case_rows` was added, and `test_wp8_contracts.py` was rerun on its final bytes: 157 passed. |
| `ruff check`, `ruff format --check`, `flake8` on the 42 changed Python files | clean (rerun on the delta files after the audit tests) |
| `mypy --platform win32` and `--platform linux` on `src/image_correction` (165 files); `mypy --strict scripts/wp8_editor_comparison.py` | clean |
| Mutants M01-M11 (copied trees, at most 2 workers, focused tests, import origin asserted; `.tmp/wp8h/reports/mutants.json`) | 11/11 killed |

### Mutants

| ID | Target family | Killing test(s) |
|---|---|---|
| M01 | score bound to another candidate | `test_score_import_refuses_an_unbound_record_and_writes_nothing` |
| M02 | ground record enabling `approved_scope` | `test_c2_blocked_rows_render_their_real_outcome_and_never_enable_approved_scope` |
| M03 | not_run thinking rows stop blocking the gate (decision 37) | `test_thinking_gate_enables_only_a_paired_fix_within_the_time_ratio` |
| M04 | delivery skips packet re-verification | `test_delivery_receipt_reverifies_every_packet_file` |
| M05 | evidence gate ignores failed bindings | `test_evidence_checker_refuses_every_failure_class`, `test_admit_qwen_runs_the_real_evidence_checkers_and_records_a_refusal` |
| M06 | watchdog ignores an in-phase stall | `test_watchdog_triggers_on_each_rule` |
| M07 | debited row regenerated | `test_generation_ledger_is_contiguous_single_debit_and_bounded`, `test_debits_are_create_only_contiguous_and_bound_to_the_row_profile` |
| M08 | exempt anchor host leaves the occlusion union | `test_occlusion_bound_counts_the_exempt_host` |
| M09 | Qwen admitted before the family seal | `test_include_mode_freezes_only_base_profiles_and_defers_qwen_rows` |
| M10 | runtime imports a bundle that differs from its lineage | `test_runtime_import_settles_refused_or_partial_children_fail_closed`, `test_runtime_refuses_every_fork_binding_it_owns` |
| M11 | merged placement settings leave the planning identity | `test_prepare_refuses_another_planner_identity_before_creating_the_run[_placement_off,_placement_disabled,_placement_occlusion]` |

M01-M10 ran before the merge. The merge changed none of their target files, and each mutated text is still present exactly once, so they were not replayed (decision 110).

### not_run

- `not_run`, by policy: GPU, live service, model, provider, network and Gemini runs. All WP8 live phases, the step baseline calibration, and the Qwen requalification and include phase run in the PM's final GPU batch (decision 122).
- `not_run`, because the worktree never runs the full suite: the full suite and CI. Ubuntu CI is the canonical gate, held until the end of Plan R2 (decision 124).
- `not_run`: the private claude.ai artifact publication, which the PM performs (decisions 49/132).
- `not_run` (superseded): the earlier "main-only" C2 tests. They now run on the merged bytes.
- `not_run` (environment: the worktree has no `.venv`; a junction would resolve outside the root and is refused): the root-venv tests below must run in the main checkout after integration. Do not read their worktree failures as regressions.
  - `tests/unit/test_editor_process.py`. This branch adds two tests there, `test_editor_progress_before_ready_is_a_protocol_error` and `test_editor_progress_frames_drive_live_step_telemetry`, and extends the fake worker script with progress frames. They have not passed anywhere yet, so the PM must run this file in the main checkout.
  - `test_flux2_private_http.py::test_windows_venv_launcher_and_real_child_share_the_owned_job` and `test_cli.py::test_doctor_reports_project_environment_without_checking_secret_values`. This branch did not change these tests.
- `skipped` (absent pinned fixtures or platform, unchanged by this branch): the 7 skips listed in the checks table.

### Configuration audit

Legend:

- **Test files:** C `test_wp8_contracts.py`, E `test_wp8_evaluation.py`, L `test_wp8_live.py`, LR `test_wp8_live_runtime.py`, LP `test_wp8_live_process.py`, R `test_wp8_report.py`, S `test_wp8_editor_comparison_script.py`, G `test_wp8_grounding.py`, CT `test_contracts.py`.
- **Invalid rows:** `inv[x]` is the row `x` of C `test_invalid_profile_values_refuse`.
- **Validation and source:** every profile row is validated by the strict `WP8Settings` (`wp8_contracts.py`: extra keys forbidden, every key required, Strict types). The example source is `configs/evaluation/wp8.example.yaml`.

| Operational value | Configuration path | Validation | Example | Non-default override or failure test | Class |
|---|---|---|---|---|---|
| Profile schema | `schema_version` | Literal | `r2-wp8-settings-v1` | inv[extra-key]; strict parser rejects other schemas | protocol-bound |
| Qwen selection authority | `authority.qwen_selection_decision` | Literal 125/131; include mode needs 131 | 125 | E `test_include_mode_freezes_only_base_profiles_and_defers_qwen_rows` (131); inv[wrong-authority], inv[include-mode-under-125] | configurable (closed to user decisions) |
| Unattended batch authority | `authority.unattended_batch_decision` | Literal 127 | 127 | inv[authority-batch-other] | safety-bound |
| Kept-host authority | `authority.kept_host_decision` | Literal 126 | 126 | inv[authority-host-other] | safety-bound |
| Qwen mode | `qwen_mode` | enum, cross-checked with route 2 | `defer_stale` | E include-mode tests; inv[include-without-qwen-profile], inv[qwen-profile-in-defer] | configurable |
| C2 disposition | `c2.disposition` | enum bound to the revision | accepted | blocked branch: default test fixture, L `test_ground_phase_records_the_blocked_gate_once_and_closes_continuations`; inv[blocked-with-revision] | configurable |
| C2 revision | `c2.accepted_revision` | Literal V08 or null; equals the running code | `PLACEMENT_REFINE_V08` | E `test_accepted_c2_freeze_binds_the_running_placement_revision` (None, V07); inv[unknown-revision], inv[accepted-without-revision] | artifact-bound |
| Initial placement policy | `c2.initial_placement_policy` | Literal | review_required | inv[approved-initial-placement] | safety-bound (124b/127) |
| Sprint 4 fixture path | `suite.suite_path` | path under `configs/` | `configs/evaluation/sprint4-cases.yaml` | E `test_prepare_binds_the_configured_fixture_files_and_refuses_another[suite...]` | configurable |
| Sprint 4 fixture digest | `suite.suite_sha256` | SHA-256, equals the file | tracked digest | same test (digest mismatch refuses, nothing created) | artifact-bound |
| Case set | `suite.case_ids` | unique, 1-14, fixture order and intent | C01-C14 | C `test_case_subset_keeps_fixture_order_and_derives_w_variants`; inv[duplicate-case]; C `test_case_selection_must_match_fixture_intent` | configurable |
| W variants | `suite.reference_variant_case_ids` | subset, equals the cases with references | C01, C13 | C subset test (C13); inv[w-not-included]; C case selection ("W variants") | configurable |
| Diagnostic appendix path | `suite.supplement_path` | path under `configs/` | `configs/evaluation/wp9-diagnostic-cases.yaml` | E `test_prepare_binds_the_configured_fixture_files_and_refuses_another[supplement...]` | configurable |
| Diagnostic appendix digest | `suite.supplement_sha256` | SHA-256, equals the file | tracked digest | same test | artifact-bound |
| Diagnostic case list | `suite.supplement_case_ids` | unique, <= 16, file order | 5 cases | E `test_non_default_supplement_case_list_selects_the_diagnostic_units` (subset; out-of-order refused) | configurable |
| Diagnostic cloud | `suite.supplement_policy.allow_cloud` | false required | false | inv[cloud-supplement] | safety-bound (127) |
| Diagnostic pose change | `suite.supplement_policy.allow_pose_change` | CorrectionPolicy, named | false | E `test_non_default_supplement_policy_reaches_the_diagnostic_request` (true) | configurable |
| Diagnostic layout change | `suite.supplement_policy.allow_layout_change` | same | false | same test (true) | configurable |
| Diagnostic global edit | `suite.supplement_policy.allow_global_edit` | same | false | same test (true) | configurable |
| Diagnostic placement approval | `suite.supplement_policy.placement_approval` | review_required required | review_required | inv[approved-supplement] | safety-bound (124b) |
| Diagnostic preservation mode | `suite.supplement_policy.preservation_mode` | same; omission refused | semantic | same test (pixel_exact); inv[supplement-policy-field-omitted] | configurable |
| Diagnostic same size | `suite.supplement_policy.require_same_size` | same | true | same test (false) | configurable |
| Reference paste | `suite.supplement_policy.reference_asset_paste` | `Literal[False]` in the shared contract | false | CT `test_contracts.py` invalid policy rows | safety-bound (pixel integrity) |
| Generated-region reinsert | `suite.supplement_policy.generated_region_reinsert` | `Literal[False]` | false | CT invalid policy rows | safety-bound (pixel integrity) |
| Diagnostic edit rounds | `suite.supplement_policy.max_edit_rounds` | CorrectionPolicy bounds | 1 | same E test (2) | configurable |
| Diagnostic partial result | `suite.supplement_policy.allow_partial_result` | same | false | same E test (true) | configurable |
| Diagnostic reference images | `suite.supplement_policy.max_reference_images` | same | 0 | same E test (2; no references sent) | configurable |
| Diagnostic extra VLM calls | `suite.supplement_policy.max_extra_vlm_calls` | same | 1 | same E test (0) | configurable |
| SDXL route ID | `routes.0.route_id` | equals the family route ID | `sdxl-images-edit` | inv[route-id-mismatch] | protocol-bound |
| SDXL family | `routes.0.family` | enum, once; only Qwen may be inactive | sdxl | inv[inactive-sdxl] | configurable |
| SDXL runtime profile | `routes.0.runtime_profile` | YAML under `configs/`; selected-B checks | `configs/evaluation/wp8-sdxl.local.yaml` | E `test_route_profile_validation_refuses_non_selected_b_profiles`; inv[route-profile-outside-configs], inv[route-profile-not-yaml] | configurable |
| SDXL reference profile | `routes.0.reference_profile` | none when unsupported | null | inv[unsupported-reference-profile] | configurable |
| SDXL reference capability | `routes.0.reference_capability` | enum bound to the selected profile | unsupported | E `test_reference_capability_is_bound_to_the_selected_profile` | configurable |
| SDXL editor command | `routes.0.owned_services.0.command` | ServeCommand allowlist | editor-serve | inv[correction-not-last] | protocol-bound |
| SDXL editor service ID | `routes.0.owned_services.0.service_id` | editor-serve only; equals the profile listener | sdxl-editor | inv[editor-serve-no-id]; E `test_owned_editor_origin_must_match_the_profile_listener` | configurable |
| SDXL editor origin | `routes.0.owned_services.0.readiness_base_url` | loopback origin with a port | `http://127.0.0.1:8100` | inv[remote-readiness], inv[readiness-path]; E origin test | configurable |
| SDXL correction command | `routes.0.owned_services.1.command` | exactly one correction-serve, last | correction-serve | inv[correction-not-last] | protocol-bound |
| SDXL correction service ID | `routes.0.owned_services.1.service_id` | null for correction-serve | null | inv[editor-serve-no-id] (shape validator) | protocol-bound |
| SDXL correction origin | `routes.0.owned_services.1.readiness_base_url` | loopback; equals the profile correction origin | `http://127.0.0.1:8070` | E origin test; LP `test_ownership_check_binds_the_listener_to_the_owned_tree` | configurable |
| FLUX route ID | `routes.1.route_id` | as SDXL | `flux2-klein-images-edit` | inv[route-id-mismatch] | protocol-bound |
| FLUX family | `routes.1.family` | as SDXL | flux2_klein | inv[inactive-sdxl] (cross-check) | configurable |
| FLUX runtime profile | `routes.1.runtime_profile` | as SDXL | `configs/evaluation/wp8-flux2.local.yaml` | E `test_prepare_refuses_another_planner_identity_before_creating_the_run`; profile-path rows | configurable |
| FLUX reference profile | `routes.1.reference_profile` | YAML under `configs/` | `configs/evaluation/wp8-flux2-reference.local.yaml` | C `test_flux_reference_row_is_stale_without_a_runnable_reference_profile` | configurable |
| FLUX reference capability | `routes.1.reference_capability` | enum | requires_reference_profile | E `test_reference_capability_is_bound_to_the_selected_profile` | configurable |
| FLUX editor command | `routes.1.owned_services.0.command` | allowlist | editor-serve | inv[correction-not-last] | protocol-bound |
| FLUX editor service ID | `routes.1.owned_services.0.service_id` | as SDXL | flux2-klein-editor | E origin test | configurable |
| FLUX editor origin | `routes.1.owned_services.0.readiness_base_url` | as SDXL | `http://127.0.0.1:8101` | E origin test | configurable |
| FLUX correction command | `routes.1.owned_services.1.command` | as SDXL | correction-serve | inv[correction-not-last] | protocol-bound |
| FLUX correction service ID | `routes.1.owned_services.1.service_id` | null | null | shape validator row | protocol-bound |
| FLUX correction origin | `routes.1.owned_services.1.readiness_base_url` | as SDXL | `http://127.0.0.1:8070` | E origin test | configurable |
| Qwen route ID | `routes.2.route_id` | as SDXL | `qwen-image-images-edit` | inv[route-id-mismatch] | protocol-bound |
| Qwen family | `routes.2.family` | enum | qwen_image_2_1 | E include-mode tests | configurable |
| Qwen runtime profile | `routes.2.runtime_profile` | null in defer mode | null | include_qwen sets `configs/evaluation/wp8-qwen.local.yaml` (E include tests); inv[qwen-profile-in-defer] | configurable |
| Qwen reference profile | `routes.2.reference_profile` | none while not qualified | null | inv[unsupported-reference-profile] (validator) | configurable |
| Qwen reference capability | `routes.2.reference_capability` | enum | not_qualified (decision 73) | E reference-capability test | configurable |
| Qwen owned services | `routes.2.owned_services` | empty while inactive; include mode needs editor and correction | [] | include_qwen (8102, 8070) in E and R include tests | configurable |
| Run root | `paths.run_root` | under `runs/`, one `{run_id}` | `runs/r2-editor-comparison/{run_id}` | R `test_non_default_output_names_and_run_root_apply`; inv[run-root-outside-runs], inv[run-root-no-template], inv[run-root-traversal] | configurable |
| Manifest name | `paths.manifest_name` | one segment, `.json`, distinct | manifest.json | R `test_non_default_output_names_and_run_root_apply` (seal.json); inv[same-output-names] | configurable |
| Gallery name | `paths.html_name` | one segment, `.html` | comparison.html | R `test_non_default_sample_fraction_and_gallery_name_apply` (gallery.html) | configurable |
| Packet directory | `paths.artifact_packet_directory` | one segment | artifact-packet | R output-names test (delivery-packet) | configurable |
| Score directory | `paths.score_directory` | one segment | scores | R output-names test (ratings) | configurable |
| Scratch root | `paths.scratch_root` | under `.tmp/`, one `{run_id}` | `.tmp/wp8-{run_id}` | S `test_non_default_scratch_root_places_the_logs`; inv[scratch-outside-tmp] | configurable |
| Resident heavy models | `resources.max_resident_heavy_models` | Literal 1 | 1 | inv[two-heavy-models] | safety-bound |
| Free host RAM | `resources.minimum_free_host_ram_bytes` | 1..2^50 | 17,500,000,000 | LR `test_admission_waits_within_its_bound_then_refuses`; inv[string-for-int] | configurable |
| Cool-down | `resources.cooldown_seconds` | 0..3600 | 300 | L `test_non_default_live_bounds_reach_the_phases` (12); inv[bool-for-float] | configurable |
| Resource wait | `resources.resource_wait_timeout_seconds` | (0, 86400] | 300 | LR `test_non_default_resource_polls_and_release_tolerances_apply` (5) | configurable |
| Resource poll | `resources.resource_poll_interval_seconds` | (0, 600], <= wait | 5 | same LR test (2); inv[poll-above-wait] | configurable |
| Inventory probe timeout | `resources.resource_probe_timeout_seconds` | (0, 60] | 10 | LP `test_production_context_passes_the_configured_resource_probe_timeout` (7.5); inv[probe-timeout-61] | configurable |
| Progress poll | `resources.progress_poll_interval_seconds` | (0, 60] | 1 | L live-bounds test (0.25) | configurable |
| Cancel release deadline | `resources.cancel_release_timeout_seconds` | (0, 3600] | 60 | LR resource test (2) | configurable |
| Release poll | `resources.release_poll_interval_seconds` | (0, 60], <= release deadline | 1 | L `test_non_default_cancel_probe_delay_and_release_poll_apply`; LR resource test (0.5) | configurable |
| GPU return tolerance | `resources.gpu_return_tolerance_mib` | 0..2^20 | 64 | LR resource test (128) | configurable |
| Host RAM return tolerance | `resources.host_ram_return_tolerance_bytes` | 0..2^50 | 536,870,912 | LR resource test (1 GiB) | configurable |
| Service readiness timeout | `resources.service_readiness_timeout_seconds` | (0, 3600] | 240 | LR `test_service_session_stops_started_children_when_startup_fails` (3) | configurable |
| Service stop timeout | `resources.service_stop_timeout_seconds` | (0, 600] | 60 | L live-bounds test (7) | configurable |
| Operator command timeout | `resources.operator_command_timeout_seconds` | (0, 3600] | 600 | L live-bounds test (123) | configurable |
| Local HTTP timeout | `resources.local_http_timeout_seconds` | (0, 60] | 5 | C `test_local_http_timeout_is_consumed_and_bounded` (2.5); inv[local-http-timeout-61] | configurable |
| Generations per row | `generation.quality_generations_per_row` | Literal 1 | 1 | inv[generations-2] | safety-bound |
| Images Edit retries | `generation.images_edit_retries` | Literal 0 | 0 | inv[retries-1] | safety-bound |
| Generation deadline | `generation.generation_timeout_seconds` | (0, 900] (decision 53) | 900 | L `test_non_default_generation_deadline_and_slowdown_factor_apply` (600); inv[generation-timeout-901] | configurable within a safety bound |
| Step slowdown factor | `generation.step_slowdown_factor` | (1, 3] | 3.0 | same L test (2.0); inv[slowdown-3.5], inv[slowdown-1.0] | configurable within a safety bound |
| Step baseline policy | `generation.step_baseline_policy` | Literal pair | first_generation_calibrates | L `test_imported_only_policy_without_a_baseline_never_dispatches`; inv[baseline-policy-unknown] | configurable |
| Case seed C01 | `generation.case_seeds.C01` | 0..2^63-1; keys equal the included cases | 20261003 | C `test_each_configured_seed_reaches_only_its_own_case_rows` (1000) | configurable |
| Case seed C02 | `generation.case_seeds.C02` | same | 20261003 | same test (1001) | configurable |
| Case seed C03 | `generation.case_seeds.C03` | same | 20261003 | same test (1002); C subset test (7) | configurable |
| Case seed C04 | `generation.case_seeds.C04` | same | 20261003 | same test (1003) | configurable |
| Case seed C05 | `generation.case_seeds.C05` | same | 20261003 | same test (1004) | configurable |
| Case seed C06 | `generation.case_seeds.C06` | same | 20261003 | same test (1005) | configurable |
| Case seed C07 | `generation.case_seeds.C07` | same | 20261003 | same test (1006) | configurable |
| Case seed C08 | `generation.case_seeds.C08` | same | 20261003 | same test (1007) | configurable |
| Case seed C09 | `generation.case_seeds.C09` | same | 20261003 | same test (1008) | configurable |
| Case seed C10 | `generation.case_seeds.C10` | same | 20261003 | same test (1009) | configurable |
| Case seed C11 | `generation.case_seeds.C11` | same | 20261003 | same test (1010) | configurable |
| Case seed C12 | `generation.case_seeds.C12` | same | 20261003 | same test (1011) | configurable |
| Case seed C13 | `generation.case_seeds.C13` | same | 20261003 | same test (1012) | configurable |
| Case seed C14 | `generation.case_seeds.C14` | same | 20261003 | same test (1013); inv[missing-seed] | configurable |
| Supplement seed vi-mug | `generation.supplement_seeds.vi-mug` | 0..2^63-1; keys equal the diagnostic cases | 20261003 | same test (2000 + its index); E supplement-policy test (77) | configurable |
| Supplement seed json-lake | `generation.supplement_seeds.json-lake` | same | 20261003 | same tests | configurable |
| Supplement seed zh-mug | `generation.supplement_seeds.zh-mug` | same | 20261003 | same tests | configurable |
| Supplement seed xml-umbrella | `generation.supplement_seeds.xml-umbrella` | same | 20261003 | same tests | configurable |
| Supplement seed tags-mug | `generation.supplement_seeds.tags-mug` | same | 20261003 | same tests; inv[missing-supplement-seed] | configurable |
| Generation ceiling | `budget.max_generation_invocations` | 1..1000, admits the frozen sheet | 48 (44 BLOCKED) | C `test_non_default_dilation_and_budget_overrides_change_the_sheet`; C `test_caps_that_cannot_admit_the_frozen_sheet_refuse` | configurable |
| SDXL initial cap | `budget.phase_caps.sdxl.initial` | 0..1000, every phase named | 7 | C caps test (sdxl-initial-cap); inv[missing-phase-cap] | configurable |
| SDXL placement cap | `budget.phase_caps.sdxl.placement` | same | 2 | C blocked call sheet (0 used); E accepted freeze (48) | configurable |
| SDXL diagnostic cap | `budget.phase_caps.sdxl.diagnostic` | same | 5 | C call-sheet tests | configurable |
| SDXL cancel-probe cap | `budget.phase_caps.sdxl.cancel_probe` | same | 1 | C call-sheet tests | configurable |
| SDXL dilation cap | `budget.phase_caps.sdxl.dilation` | same | 8 | C dilation/budget override test; inv[missing-phase-cap] | configurable |
| FLUX initial cap | `budget.phase_caps.flux2_klein.initial` | same | 8 | C call-sheet tests | configurable |
| FLUX placement cap | `budget.phase_caps.flux2_klein.placement` | same | 2 | as SDXL placement | configurable |
| FLUX diagnostic cap | `budget.phase_caps.flux2_klein.diagnostic` | same | 5 | C call-sheet tests | configurable |
| FLUX cancel-probe cap | `budget.phase_caps.flux2_klein.cancel_probe` | same | 2 | C caps test (flux-cancel-cap) | configurable |
| FLUX dilation cap | `budget.phase_caps.flux2_klein.dilation` | same | 8 | C dilation/budget override test | configurable |
| Active runtime budget | `budget.total_active_runtime_seconds` | (0, 604800] | 43,200 | LR `test_non_default_runtime_budgets_apply` (1000) | configurable |
| Wall runtime budget | `budget.total_wall_runtime_seconds` | (0, 604800], >= active | 72,000 | same LR test (2000); inv[wall-below-active] | configurable |
| Baseline dilation | `dilation.baseline_mask_dilation_px` | Literal 0 | 0 | inv[baseline-dilation-2] | safety-bound (0-px baseline) |
| Probe widths | `dilation.probe_widths` | ascending unique 1..64, <= 4 | [2, 4] | C dilation/budget override test; inv[unsorted-widths] | configurable |
| Variants per editor | `dilation.max_case_variants_per_editor` | 0..8 | 4 | C dilation override; E `test_dilation_selection_freezes_a_ranked_subset_after_the_baseline` | configurable |
| Defect minimum | `dilation.defect_min_score` | 1..4 | 1 | E `test_non_default_defect_minimum_excludes_milder_defects` (3) | configurable |
| Defect order | `dilation.defect_order` | Literal | severity_desc_case_variant_asc | inv[defect-order-other] | protocol-bound |
| Inner feather | `dilation.inner_feather_px` | Literal 0 | 0 | inv[feather-1] | safety-bound (decision 30) |
| Thinking stages | `thinking.measured_stages` | planner/audit, unique | [planner, audit] | C `test_unmeasured_thinking_stage_is_explicit_not_run` ([planner]) | configurable |
| Thinking time ratio | `thinking.max_time_ratio` | [1, 2] (decision 37) | 2.0 | R `test_non_default_fixed_failure_minimum_keeps_a_single_fix_off` (1.5); inv[thinking-ratio-2.5] | configurable within a safety bound |
| Fixed-failure minimum | `thinking.min_fixed_failures` | 1..100 | 1 | same R test (2) | configurable |
| Thinking regressions | `thinking.max_regressions` | Literal 0 | 0 | inv[thinking-regressions-1] | safety-bound (decision 37) |
| Thinking budget tokens | `thinking.thinking_budget_tokens` | 1..65536, < output | 2048 | E `test_derived_profiles_change_only_store_dilation_and_one_thinking_stage`; inv[thinking-budget-not-below-output] | configurable |
| Thinking output tokens | `thinking.max_output_tokens` | 2..65536 | 4096 | same E test | configurable |
| Native cancel probe | `cancel_probe.native_case_id` | included, editable N case | C03 | C `test_non_default_native_cancel_probe_case_selects_the_probe_rows` (C04); inv[native-probe-not-included] | configurable |
| Reference cancel probe | `cancel_probe.reference_case_id` | W case or null | C01 | C subset test (null); inv[reference-probe-not-w] | configurable |
| Cancel delay | `cancel_probe.cancel_after_running_seconds` | 0..900 | 5.0 | L cancel-probe test (1.5) | configurable |
| Rubric path | `scoring.rubric_path` | path under `configs/` | `configs/evaluation/wp8-rubric.yaml` | E `test_prepare_binds_the_configured_rubric_file_and_refuses_another` (alternate file); inv[rubric-outside-configs] | configurable |
| Rubric digest | `scoring.rubric_sha256` | SHA-256, equals the file; scores bind it | tracked digest | same E test (mismatch, invalid rubric); R score import (other-rubric) | artifact-bound |
| Primary scorer ID | `scoring.primary_scorer.scorer_id` | RegistryId, distinct | wp8-primary-sol | R `test_non_default_scorer_identity_binds_the_imported_scores` (wp8-primary-astra); inv[same-scorers] | configurable |
| Primary scorer host | `scoring.primary_scorer.host` | codex/claude-code/human | codex | R score import (unconfigured scorer) | configurable |
| Primary scorer model | `scoring.primary_scorer.model_id` | RegistryId | gpt-6.1-sol | R scorer test (gpt-6-astra); R import (other-scorer-model) | configurable |
| Primary scorer role | `scoring.primary_scorer.role` | must be primary | primary | role validator (`scorers`) | protocol-bound |
| PM scorer ID | `scoring.pm_scorer.scorer_id` | distinct | wp8-pm-opus | inv[same-scorers]; R adjudication test | configurable |
| PM scorer host | `scoring.pm_scorer.host` | enum | claude-code | R import (pm-before-sample) | configurable |
| PM scorer model | `scoring.pm_scorer.model_id` | RegistryId | claude-opus-5-5 | R adjudication test | configurable |
| PM scorer role | `scoring.pm_scorer.role` | must be pm_sample | pm_sample | role validator | protocol-bound |
| PM sample fraction | `scoring.pm_sample_fraction` | (0, 1] | 0.2 | R sample-fraction test (0.5); inv[pm-fraction-0] | configurable |
| PM sample seed | `scoring.pm_sample_seed` | 0..2^63-1 | 20261003 | R sample-fraction test (7) | configurable |
| Manifest bound | `limits.max_manifest_bytes` | 1 KiB..64 MiB | 8,388,608 | E `test_non_default_manifest_bound_refuses_the_seal_and_writes_nothing` (1024) | configurable |
| Row bound | `limits.max_row_bytes` | 1 KiB..16 MiB | 2,097,152 | E `test_receipt_size_and_run_identity_are_bounded` (1024) | configurable |
| Score bound | `limits.max_score_bytes` | 256 B..16 MiB | 1,048,576 | R `test_score_import_bounds_duplicates_and_create_only` (256) | configurable |
| Report bound | `limits.max_report_bytes` | 1 KiB..128 MiB | 16,777,216 | R `test_render_refuses_a_shadowing_layout_an_oversize_gallery_and_version_exhaustion` | configurable |
| Row count bound | `limits.max_rows` | 1..4096 | 256 | R score import (max_rows 1); C row-key tests | configurable |
| Review text bound | `limits.max_review_text_characters` | 16..65536 | 2048 | L live-bounds test (16) | configurable |
| Asset formats | `delivery.allowed_asset_formats` | png/jpeg/webp, unique | [png, jpeg, webp] | R `test_reviewer_text_is_escaped_and_custom_labels_and_formats_apply` ([jpeg]) | configurable |
| Delivery mode | `delivery.private_delivery_mode` | Literal | local_html_and_private_claude_artifact | inv[public-delivery] | safety-bound (decision 49) |
| SDXL column label | `delivery.column_labels.sdxl` | printable ASCII, distinct, 1-64 | SDXL | R custom-labels test; inv[column-label-blank], inv[column-label-duplicate], inv[column-label-markup] | configurable |
| FLUX column label | `delivery.column_labels.flux2_klein` | same | FLUX.2 Klein | R custom-labels test | configurable |
| Qwen column label | `delivery.column_labels.qwen_image_2_1` | same, required for every family | Qwen-Image-2.1 (1536x1024) | R custom-labels test; inv[column-label-missing] | configurable |
| Rubric schema | rubric `schema_version` | Literal | r2-wp8-rubric-v1 | E rubric test (invalid rubric refused) | protocol-bound |
| Rubric identity | rubric `rubric_id` | RegistryId; file digest bound | wp8-visual-rubric-v1 | E rubric digest test | artifact-bound |
| Rubric anchors (semantic, preservation, naturalness, defect severity) | rubric `*.anchors` | exactly five strings 1-512 | tracked text | E rubric test (alternate rubric freezes under its digest) | configurable (display, digest-bound) |
| Semantic threshold | rubric `semantic_threshold` | 0..4 | 3 | C `test_non_default_rubric_thresholds_apply[semantic]` | configurable |
| Preservation threshold | rubric `preservation_threshold` | 0..4 | 3 | C `test_non_default_rubric_thresholds_apply[preservation]` | configurable |
| Naturalness threshold | rubric `naturalness_threshold` | 0..4 | 3 | C `test_non_default_rubric_thresholds_apply[naturalness]` | configurable |
| Requirement verdicts | rubric `requirement_verdicts` | exactly met/failed/unverifiable | the three | E rubric test (two verdicts: "rubric is invalid") | protocol-bound |
| Preservation verdicts | rubric `preservation_verdicts` | exactly preserved/violated/unverifiable | the three | `WP8Rubric.complete` validator | protocol-bound |
| C01/C13 editor dispatch | `configs/evaluation/sprint4-cases.yaml` `send_to_editor` | fixture loader | true (C08 false) | `test_evaluation_cases.py` fixture tests; C W-variant derivation | configurable (decision 71) |
| Shared planning identity | runtime profiles: `vision`, `segmentation`, `requirement_planner`, `placement_planning`, `policy`, correction actor and store | equal across non-thinking route profiles | derived from the route profiles | E `test_prepare_refuses_another_planner_identity_before_creating_the_run` (4 cases); M11 | configurable (runtime profile is the source of truth) |
| Fork packet byte bound | runtime `correction.service.max_metadata_bytes` | existing correction setting | profile value | `test_reviewed_fork.py::test_fork_packet_parser_is_bounded_strict_and_closed` | configurable (existing) |
| Reference image byte bound in a fork | runtime `correction.service.max_image_bytes` | existing setting | profile value | `test_reviewed_fork.py::test_reviewed_forks_bind_route_and_reference_variants` | configurable (existing) |

### Retained literals in the changed path

| Literal | Location | Class | Reason |
|---|---|---|---|
| Schema identifiers `r2-wp8-*-v1`, `editor-step-telemetry-v1`, `reviewed-plan-lineage-v1`, lineage media type, `_SEMANTIC_PREFIX` | WP8 modules, `editor_progress.py`, `reviewed_plan_lineage.py` | protocol-bound | wire and record identities |
| Reason codes (`c2_*`, `placement_not_permitted`, live stop codes, `planning_requires_review`, review outcome codes) | `wp8_contracts.py`, `wp8_live_io.py`, `wp8_live.py`, `wp8_grounding.py`, `correction_review_operator.py` | protocol-bound | fixed application identifiers; parity tests with the runtime and coordinator |
| `PLACEMENT_WIRE_CODES`, `ACCEPTED_PLACEMENT_REVISION` | `wp8_grounding.py` | protocol- and artifact-bound | equal to the merged `observation_audit` (tested) |
| `ANCHOR_HOST_MIN_IOU` 0.9, `ANCHOR_RELATIONS` on/in | `wp8_grounding.py` | safety-bound | decision 126 |
| `MAX_GENERATION_TIMEOUT_SECONDS` 900, `MAX_STEP_SLOWDOWN_FACTOR` 3 | `wp8_contracts.py` | safety-bound | decision 53 upper bounds; values are configurable below them |
| `MAX_RUNTIME_SECONDS` 604800, `MAX_*_BYTES`, `MAX_*` counts, `MAX_PROGRESS_FRAMES`, `MAX_LINEAGE_*`, Field `max_length`s | parsers and validators | protocol-bound | bounded parser limits |
| `_FAMILY_ROUTE_IDS`, readiness paths `/health`, `/health/live` | `wp8_contracts.py` | protocol-bound | route and service protocol |
| Run-root layout names (`store`, `profiles`, `plan`, `receipts`, `reports`, ...) | `wp8_evaluation.py`, `wp8_live.py`, `wp8_report.py` | protocol-bound | layout inside the configured run root |
| `_ARTIFACT_HOST` claude.ai and artifact path pattern | `wp8_report.py` | safety-bound | decision 49 private delivery |
| `_FIXED_ENVIRONMENT`, `_CACHE_DIRECTORIES`, `_SYSTEM_ENVIRONMENT` | `wp8_live_process.py` | safety-bound | project-local caches and a credential-free child environment (CLAUDE.md section 6) |
| `_LOG_LIMIT` 9999, `MAX_BOUNDARY_ATTEMPTS` 4 | `wp8_live_process.py`, `wp8_live_io.py` | protocol-bound | bounded numbering and retries |
| `_REFERENCE_IMAGE_DIRECTORIES` {outputs, runs}, `_PACKET_DIRECTORIES` {runs} | `correction_review_operator.py` | safety-bound | project-root containment |
| `HISTORICAL_LUNA_*` | `evaluation_replay.py` | artifact-bound | recorded identity of historical artifacts (not relabelled) |
| Script exit codes 0/1/2, `MAX_EVIDENCE_DETAIL_CHARACTERS` 1024 | `scripts/wp8_editor_comparison.py` | protocol-bound | CLI protocol |
| Test values (seeds 7/77, bounds, labels) | tests | test-only | labelled test inputs |

No literal is classified `defect`.

### Self-review (single-pass checklist on the whole diff)

| Dimension | Checked | Result |
|---|---|---|
| Correctness and acceptance | plan section 11 rows W1-W6 and the section 13 CPU-provable list | met. The accepted-C2 branch is proven on real V08 code. Live phases are `not_run`. |
| Edge and failure paths | refusal tests assert no run root, receipt or record is written | met |
| Security and secrets | no `.secrets/` access; credentials stay opaque paths; child environment credential-free; private delivery only | met |
| Evidence binding | fork lineage, score, rubric, scorer and planning identity; evidence scopes with the two new modules | one merge-integration gap found and fixed (planning identity, M11) |
| Authorization | `approved_scope` never enabled; review-required initial placement; cloud off; Qwen admitted only after the family seal | met (M02, M09) |
| Configuration audit | every profile leaf, rubric value and fixture flag has a row, a test and a literal class; citations checked against the test sources by script | met. The distinct per-key seed test was added in this pass. |
| Lifecycle and cleanup | owned children, retained unverified owners, proven teardown; no process left running | met (unit doubles only) |
| Tests | final focused run, delta rerun, Hypothesis properties, 11 mutants | met, except 17 root-venv tests that cannot run in a worktree (not_run) |
| Docs | task file only (decision 113) | repository docs are deferred to acceptance |

### Residuals and open questions

Each is fail-closed or a documented limit:

1. Candidate review assumes that accept and reject need no VLM or SAM call.
2. A rejected job left in `candidate_queued` blocks the next start (fail-closed).
3. TOCTOU between packet validation and the operator's read. The parent evidence and the reference bytes the packet names are digest-checked at use (`correction_review_operator.py`, the evidence check in the parent read and the reference digest check in the asset read).
4. The baseline identity may differ per dilation profile, so each dilation identity calibrates once.
5. An unresolved registration leaves job-begin open and is charged its full bound.
6. The thinking gate treats any `not_run` thinking case as a blocker.
7. Score imports read only from `runs/`.
8. The defensive "child prompt identity differs" check is unreachable.
9. `wp8_grounding.c2_code_revision()` keeps its lazy, fail-closed import, although the C2 code is merged. A direct import would be a simplification, not a fix.
10. Stale lines in `tasks/R2_P7_WP8_PLAN.md` (about 23, 211, 229, 259, 270, 274) predate decisions 131/132 and the C2 merge. I did not edit them; the PM decides.

### Notes

- Early in the task I accidentally created a placeholder file in the main project `.tmp`. I deleted it at once; nothing else was written outside this worktree.
- The scratch under `.tmp/wp8h/` is deleted at handoff, except the cited reports: `reports/mutants.json`, `reports/final-focused.log`, `reports/final-focused.xml`, `reports/delta-focused.xml` and `reports/candidate-manifest.json`.
- Docs once at acceptance (decision 113): this attempt did not update the README, `docs/`, the notes index, `implementation-notes.md` or `tasks/LESSONS_LEARNED.md`. The accepted attempt or the PM does this at integration: WP8 harness usage (`scripts/wp8_editor_comparison.py`, the evaluation profile and rubric), the `correction-fork` CLI, `GET /v1/step-telemetry`, and the root-venv worktree lesson recurring here.

## Handoff

- **Current status:** attempt 1 is complete and ready for review: Sol 6.1 and Gemini under decision 135, then Opus on the final integration candidate. The manifest is frozen with base = merge `333184e`.
- **What was already done:** W1-W6, accepted-C2 W4 on the merged V08 code, the planning-identity integration fix, 11/11 mutants killed, the row-by-row audit, and lint and mypy clean on both platforms.
- **What the next agent must do:**
  - Reviewers: verify the manifest hashes and review the delta (no full suite).
  - PM, in the main checkout after integration: run `tests/unit/test_editor_process.py`, which includes two new root-venv tests that have never passed anywhere, plus the two other root-venv tests named under not_run.
  - PM: commit the post-merge delta, integrate, run CI at the plan end, and run the WP8 live phases in the final GPU batch.
- **What must not be repeated:** the WP8 plan and its reviews, the C2 work, the mutants whose targets did not change, Qwen requalification outside the include phase, and the full suite in a worktree.
