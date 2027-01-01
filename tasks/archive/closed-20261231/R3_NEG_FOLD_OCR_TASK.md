> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 negation reuse option, fold entity binding, OCR thread refusal (decisions 680, 681, 683)

R-IDs: R-261. Branch `r3-neg-fold-ocr` from batch `50e3a48c`. Source clusters: `tasks/R3_CI_TRIAGE_93_TASK.md` rows C11, C21, C30.

## Acceptance documentation Step 0 (decision 336, R-261)

Scope is the docs pass for decisions 680, 681 and 683. The brief identifies the accepted source as `fa868a3e`, merged in `723f2cab`, with worktree HEAD `8a6f8f9a`. The implementation history below records the earlier worker state.

### Unknowns and failure modes

- The policy controls correction's reuse of a frozen generation bundle. Confusing it with generation's `untrusted_ledger.negation_judge.unknown_policy`, fresh retrieval, or ordinary verified-bundle reuse would misstate its reach. Unproven polarity, known exclusions, bundle admission failures and the acceptance cap have distinct meanings.
- The order check's `taken` values are exact source spans of ENTITY carriers named by this command's `covered_by`. Same spelling elsewhere and other commands' carriers supply no authority. A rejected fold retains the command and its obligations.
- The OCR ceiling is the native signed int32 width. The count stays configurable and invalid values fail profile validation before worker allocation. A generic shared-resources statement currently obscures this exception.
- The live decisions index is already over its budget by 26,620 characters. Its hook expects `applied: pending` or a list of repository paths. A hybrid marker is malformed. Archiving needs to keep verbatim rows discoverable by the index and its readers.
- The requested two-arm image comparison is pending. Historical CPU evidence, pre-existing live runs and the merged option must retain their actual scopes.

### Ranked questions for PM review

1. Who owns the decisions-index budget repair? Proposed answer: PM coordinates same-change archiving with existing readers and retains the three rows in the live index. Defer the marker edit until that scope is assigned. Keep the 35,000-character limit.
2. Where should decision 683's remaining work stay visible? Proposed answer: use a valid `applied:` path marker for the profile option, followed by a separate measurement-pending statement in the rule cell. Keep the entire pre-registration and both-arms instruction in that cell and link to it from R-261.

### Research evidence

| Question | Source and version | Read | Finding | Class |
|---|---|---|---|---|
| What can a checker fold? | `src/image_correction/requirement_ledger.py:2251-2271` in the brief's merged worktree, `contracts/REQUIREMENT_PLANNER.md:32-39` | Raw | `taken` must be an exact-span subset of this command's declared ENTITY carriers. The existing non-order and missing-hash refusals still apply. | Source-verified |
| Where is the OCR range enforced? | `src/image_correction/config.py:6480-6490`, `src/image_correction/ocr_worker_core.py:84,125-130`, this task's implementation audit | Raw source and audit summary | The profile refuses counts outside `1..2,147,483,647` or of a non-integer type. The worker guards the same range and uses `wait_limits.bounded_int32` at the native call. The implementation audit records the installed Torch header check. | Source-verified |
| What does the reuse option admit and record? | `src/image_correction/config.py:8713,15057-15058`, `auto_reference_keywords.py:115-175`, `auto_reference_stage.py:452-510,685-690,829-862`, `auto_reference_evidence.py:451-460,814-831`, `generation_pipeline.py:5603-5622,5656-5668`, `generation_correction_skip.py:30-55,68-96` (paths under `src/image_correction/`) | Raw | Exact required `refuse`/`allow` policy. The scoped `allow` path uses already-matched requirements, enforces the existing exclusions, verifies bundle identity, keyword/facet binding and expiry, and makes no fresh retrieval call. It records actual reuse and matched IDs in correction evidence and actual reuse in the bound generation correction outcome. The negation cap remains unliftable. The refusal value is omitted from the compatible runtime identity projection, while the resolved profile still declares it. | Source-verified |
| How do docs markers and budgets work? | `tools/agent-workflow/decisions_applied.py:26-68`, `tools/agent-workflow/doc_budgets.json`, `tools/agent-workflow/hooks/session_context.py:177` | Raw | Paths only in an applied marker. Measure decoded Unicode characters with universal newlines. | Source-verified |

### Per-file plan after PM approval

Sizes are current pre-plan Unicode character counts, with CRLF/CR normalized to LF, using `tools/agent-workflow/doc_budgets.json`. “Unlisted” means the project map sets no budget for that path. File lines refer to the pre-plan documents.

| File and lines | Gap and planned edit | Characters / budget |
|---|---|---:|
| `configs/README.md:69,78-79,287-288,711,781,784` | Link the fold guard to its contract. Add the OCR native-width exception link beside the shared resources rule. Own the new required `correction.references.frozen_reuse_unproven_negation` key beside the generate-then-correct configuration and link to it from the related reference-settings entry. Show exact `refuse`/`allow`, all 16 visible declarations explicitly set to `refuse`, no source default, missing/null/unknown refusal, a profile example, and the config-identity treatment. Link to the flow contract for behavior. | 265,028 / unlisted |
| `docs/generation-pipeline.md:26,144,171,194,197` | Own the correction-handoff behavior and evidence fields for decision 683. The current handoff description omits the opt-in and the blanket correction keyword claim omits frozen reuse. Describe matched frozen requirements, existing exclusion/admission checks, success and refusal markers (`frozen_reused_under_unproven_negation`, `frozen_unproven_requirement_ids`, `frozen_reuse_refused_under_unproven_negation` in correction evidence, with the success marker in the generation correction outcome), and ordinary fresh retrieval as a separate path. Add `auto_reference_negation_scope_unproven` to the cap discussion and distinguish it from the generation-stage `negation_scope_unproven` reason. Point readers to the settings and skip-rule owners. | 63,322 / unlisted |
| `contracts/REQUIREMENT_PLANNER.md:32-42` | Own the 680 admission rule by extending the existing failure list with `taken` outside the exact source spans of this command's declared ENTITY carriers. Include the own-carrier cross-segment control. | 41,280 / unlisted |
| `prompts/vlm/requirement-planner.md:9-11,57` | Link the command guidance to the corresponding contract so readers can find the checker validation after the planner reply. Keep the runtime prompt and wire schema as recorded. | 18,769 / unlisted |
| `docs/note/R3-ocr-readers.md:14-16,30-35` | Own the 681 operator rule. Add `ocr.resources.cpu_threads`, required strict integer `1..2,147,483,647`, load-time refusal before worker division, shared sink conversion, and existing CPU evidence. O4 live evidence predates 681. | 4,858 / unlisted |
| `docs/note/R3-CEILING-SWEEP.md:11,23,25` | The OCR thread row still claims an inline native bound. Replace that claim with the shared conversion and link the load-time refusal to the OCR note. The adjacent unsigned frame-width row concerns a distinct limit. | 7,245 / unlisted |
| `docs/note/R3-always-image.md:49-51` | Clarify that the skip allowlist recognizes `auto_reference_negation_scope_unproven`, with a link to the generation flow. Keep the existing exact `completed_unverified`/reason requirements and `always` behavior as the skip contract. | 12,799 / unlisted |
| `docs/note/R3-auto-add.md:22-30` | The older `negation_judgement` row describes exclusion and refusal without the frozen exception. Keep the row scoped to the original fresh reference behavior and link the later option for a frozen generation handoff. | 19,743 / unlisted |
| `docs/note/N078-generation-pipeline-design.md:102-105,167-168,219-221` | Add a short current-implementation pointer in 3.7 to the authoritative frozen handoff description. Keep the dated proposal and its separate generation-retrieval negation row as evidence. | 49,242 / unlisted |
| `docs/note/README.md:33,42,159` | Refresh the OCR and ceiling entries with the 681 source/CPU verification scope and link from the automatic-reference note entry to the current 683 behavior. Reuse existing entries. | 105,720 / unlisted |
| `tasks/REQUIREMENTS.md:64,341,346` | Add a short R-261 evidence pointer for 680/681/683 and link to the 683 decision for pending measurement. Preserve the gate, its status, and the unrelated R-050 and R-266 claims. | 78,692 / unlisted |
| `tasks/DECISIONS_INDEX.md:206-209` | Set the exact markers below. Keep the pending measurement in the 683 rule cell, with the user quotes and condition for completion. Existing budget deficit needs PM-coordinated same-change repair. | 61,620 / 35,000 |
| `tasks/R3_NEG_FOLD_OCR_TASK.md` (this section) | Record Step 0 and the handoff. After approval record doc checks with the acceptance work, preserving the earlier runtime report. | 44,123 / unlisted |

Planned markers, each backed by implementation paths:

- 680: `applied: src/image_correction/requirement_ledger.py, contracts/REQUIREMENT_PLANNER.md`
- 681: `applied: src/image_correction/config.py, src/image_correction/ocr_worker_core.py, docs/note/R3-ocr-readers.md`
- 683: `applied: src/image_correction/config.py, src/image_correction/auto_reference_stage.py, docs/generation-pipeline.md`. Rule cell addition: “Profile option applied in `723f2cab`. Measurement pending for the pre-registered negation cases on the Codex image tool and FLUX.2 Klein, under both `refuse` and `allow`.” The existing requirement to show the case list before running and show the images stays in the rule cell.

### Sibling sweep and disposition

The scoped search covered `docs/` (including `docs/note/`), `README.md`, `configs/README*`, `contracts/`, `prompts/`, `tasks/REQUIREMENTS.md`, `tasks/DECISIONS_INDEX.md` and the two rule files. Search families included `correction.references`, `negation_judgement`, frozen bundles and reuse, `cpu_threads`, OCR resources and `ocr-v1`, `covered_by`, fold/check and `taken`, and cap/skip reason vocabularies. Edited candidates are in the plan above. Other pertinent hits:

| Files and lines | Disposition |
|---|---|
| `README.md:3,218`, `docs/README.md:19`, `contracts/README.md:7,41,43,57` | Current service/wire summaries already link to the owners. The affected OCR config is service-side. Historical bundle schema and signal contracts carry no setting or cap inventory. |
| `docs/deployment.md:308,415`, `docs/gpu-execution.md:87,97,120`, `docs/note/R3-service-resources-audit.md:66,86,95,119,122`, `docs/note/R3-service-scaling-design.md:7,40,67`, `docs/note/R3-text-check.md:10,26,32` | Current topology and service descriptions, or scoped planning evidence. The shared admission figures and reader-selection contract require no change. |
| `docs/note/N067-feature-configuration-matrix.md:3,94,141-142`, `docs/note/R3-config-effect-findings.md:297-303`, `docs/note/R3-vlm-gaps-1a.md:11,18-24`, `docs/note/README.md:155` | N067 and the findings table are dated inventories. Judge provider, reference wiring and lifecycle sibling entries still apply. The current configuration guide owns the new key. |
| `docs/architecture.md:173`, `docs/retrieval.md:30-35,48,51`, `docs/knowledge-platform.md:5,21,24,168`, `docs/verification.md:13-15`, `docs/editors.md:113` | Existing projections, rights, bundle integrity and identity-cap rules still apply. The correction handoff owns the new opt-in. |
| `docs/note/N075-automatic-mode-gate-map.md:25,32,74`, `docs/note/N085-generation-reference-verification.md:19-21,61-62`, `docs/note/R3-automatic-concept-retrieval.md:68-82,96-98` | Existing support authority, every-member-kept check and concept-route checks still apply. |
| `docs/note/R3-model-memory-pass.md:7,12,21`, `docs/note/README.md:138,197`, `prompts/README.md:43`, `prompts/vlm/generation-reference-verify.md:5`, `prompts/vlm/model-memory-confirm.md:5`, `prompts/vlm/merged-vlm.md:42` | Narrow cap/route descriptions. Model-memory eligibility remains limited to `identity_unreferenced`. Existing reference and concept prompt scopes still apply. |
| `prompts/README.md:20,54`, `docs/note/R3-vast-round-plan.md:153-166`, `docs/note/README.md:188` | Planner prompt index and checker qualification procedure. Decision 680 changes the application's fold admission. Previously recorded checker counts retain their measured scope. |
| `docs/note/N003-reference-knowledge-architecture.md:146`, `docs/note/N042-astra-pipeline-audit-1.md:246`, `docs/note/N056-semantic-negation-and-count-truth.md:63,209`, `docs/note/N077-generate-then-correct-flow.md:7,30,50`, `docs/note/N086-model-capability-vs-guardrails.md:17,31`, `docs/note/R3-experiment-gap-audit.md:3,43,71,113,127,129,133,239-240`, `docs/note/R3-fable-pipeline-review.md:29,65,109,140`, `docs/note/R3-requirement-experiment-assessment.md:91,115`, `docs/note/R3-pipeline-survey.md:216,221,223,251` | Historical design, analysis and audit snapshots. The older negation-cap discussion is scoped to its inspected release and existing cases. |
| `AGENTS.md:88` and `CLAUDE.md:88`, `tasks/STATUS.md` | Existing rules still cover negation and configuration. Both rule files measured 28,951 / 29,000 characters and had identical SHA-256. Status is PM-owned. |

### Finish checks and handoff

- After PM approval, reconcile the approved doc edits with the source and existing audit below. Check links, cross-references, exact marker syntax/paths and the final character budgets, including the existing decisions-index deficit. Verify the pending measurement language and inspect the docs-only diff within the PM's Git rules. Runtime tests and the Codex image tool / FLUX.2 Klein comparison are `not_run` for Step 0.
- **Current status** — `REVIEWING`. Step 0 awaits the PM's plan read per `tasks/PM_WORKFLOW_RULES.md:22`.
- **What was already done** — Inspected the merged source and the configuration, contract and cap siblings. Checked current sizes and produced the per-file plan. Scoped PowerShell `Select-String` supplied the search because `rg` was unavailable. Local recall used `recall.py build --db .tmp/negdocs/recall.sqlite` and searches for `frozen reuse unproven negation` and `taken OCR threads` against that database.
- **What the next agent must do** — Review the plan and coordinate the existing index budget deficit before applying the accepted docs pass. Host policy refused the scratch cleanup command. The local recall database `.tmp/negdocs/recall.sqlite` measured 12,759,040 bytes before that refusal.
- **What must not be repeated** — Reuse the recorded runtime checks and leave the two-arm measurement to its registered PM run. Keep PM-owned state files and both rule files outside the edit set.

## Decisions-index budget repair Step 0 (decision 336, R-261)

### Unknowns and failure modes

- Moving a table row changes the marker checker's input and can remove a pending decision from SessionStart. A search hit in an archive does not restore either behavior. The archives also contain historical copies of live rows, so counting every match would change the baseline by including duplicate or out-of-scope rows.
- Moving a row verbatim can also strand an `archive/...` relative link under `tasks/archive/`. The first candidate, 341, already has such a link. A compatible migration needs to preserve the link target without editing the moved line.
- The baseline checker depends on the existence of each local marker path under `--root .`. Decision 654's marker is unresolved in this worktree. The brief keeps row 654 live and excludes local PM-state edits.

### Ranked questions for PM review

1. Can the workflow readers and their regression tests be changed before any migration? Proposed answer: add explicit canonical-archive discovery to the checker and pending-decision hook, keep historical snapshots out of the counted row set, and verify provenance and deduplication. Align the settled index and canonical uniqueness checks with the same row set if those readers must resolve all moved decisions. This is outside the current write scope.
2. What evidence path should decision 654 use in a worktree? Proposed answer: have the PM identify a real repository path that records or verifies the decision without exposing the local profile. The current local-only path cannot satisfy `bad 0` here.

### Plan and stop check

1. Measured `tasks/DECISIONS_INDEX.md` at **61,620 Unicode characters**, **208 dated decision rows** and **zero dated decision rows before 340**. The budget is 35,000. Preserving its header and legend and moving any actual row would reduce the default checker's count. The oldest live row is `tasks/DECISIONS_INDEX.md:30` (341, `applied: pending`). It would disappear from SessionStart's pending input.
2. Identified `tasks/archive/DECISIONS_INDEX-applied-20261121.md:1-6` as the existing dated verbatim-move precedent. Its scope is applied and superseded rows. Pending rows need an explicit destination with compatible reader discovery, a live pointer, and verified link targets for their verbatim lines. Existing archives remain untouched.
3. Ran the baseline command from this worktree before any move: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B -I tools/agent-workflow/decisions_applied.py check --root .`. Exit **1**, `rows from 340: 208; applied 15; pending 192`, `bad 1`. It reported `DECISIONS_INDEX.md:180 decision 654: unresolved applied marker` (the CLI places backticks around `applied:`). Source scope is the live file at `decisions_applied.py:23,115,127-139`, with lower bound 340 at `memory_hooks.json:25`.
4. Stop before the first move, per the brief. After the blockers are addressed in authorized scope, move the oldest eligible rows in current file order, keep 640 onward and the header/legend live, compare exact moved bytes and aggregate canonical row count, confirm 35,000 characters or fewer and checker `bad 0`, then apply the approved docs plan and run the reader tests once through the limiter. Check links and protected-file hashes there. The index still measures 61,620 characters with 208 dated rows. No post-move checker, pytest, formatter, mutation or live run was performed.

### Reader class sweep and research evidence

Source-verified in this worktree using `git grep -l DECISIONS_INDEX -- tools tests`, a line-number search for index paths and discovery keys, and raw source reads. Scoped recall queried `verbatim archive decision index pending row` against `.tmp/negdocs/recall.sqlite`. The baseline checker result above is a direct CLI observation.

| Reader or test | Archive behavior |
|---|---|
| `tools/agent-workflow/decisions_applied.py:23,82-99,115,127-139` | Live only by default. `--index` supplies one file. Every moved live row currently contributes to the baseline count. Blocks the move. |
| `tools/agent-workflow/hooks/session_context.py:273-287,415-425` | Pending and bad-marker display scans only live text. Moving row 341 removes it from this input. Blocks the move. |
| `tools/agent-workflow/hooks/session_context.py:122-140,443-450` | Newest-row summary takes only live text. The budget warning reads the live file size at line 177. The separate settled summary reads generated state at line 290. |
| `tools/agent-workflow/recall.py:43-52,152-173,209-214,493-505` | Full-text build indexes all `tasks/archive/*.md` and recognizes dated decision rows. `build --settled` reads the live file plus `DECISIONS_INDEX-[0-9]*.md`, so the dated applied archive pattern is outside that reader's scope. |
| `tools/agent-workflow/hooks/question_guard.py:115-135,155-159`, `tools/agent-workflow/guard_config.json:77-78` | ID validation searches both live and `DECISIONS_INDEX-*.md` archives. It validates ID presence. |
| `tools/agent-workflow/doc_id_unique.py:33-41,72-76`, `tests/unit/test_r3_audit_nonhook.py:312-322,339-345` | Live-only decision uniqueness check, with synthetic and real-live-file coverage. Uniqueness across canonical live and moved rows would be outside its current view. |
| `tests/unit/test_config_key_effect.py:118-126,233-265,705`, `tests/unit/test_warm_pool_config.py:301-315` | Both search the live index and `DECISIONS_INDEX-*.md` for decision provenance. The allowlist module names the provenance rule at `tests/support/config_effect_allowlist.py:32`. |
| `tests/unit/test_r3_memory_hooks_session.py:332-350,475-484`, `tools/agent-workflow/tests/test_session_context.py:125-165`, `tools/agent-workflow/tests/test_standing_rules.py:196-204,232` | Live-only fixtures, summaries or live-budget assertions. No test in these readers supplies an archived pending row. |
| `tests/unit/test_r3_memory_hooks_tools.py:238-245,348-458`, `tools/agent-workflow/tests/test_recall.py:48-74,255-283` | Recall fixtures cover search, including a numbered archive in the unit suite. Marker checks scan a supplied text or single `--index` path. |
| `tools/agent-workflow/tests/test_question_guard.py:101-106,336-340,379`, `tools/agent-workflow/tests/test_c7_contract.py:464-467,602` | Question tests include a numbered archive fixture; C7 supplies explicit fixture paths and a live fixture for the session check. |
| `tools/agent-workflow/README.md:281-296`, `tools/agent-workflow/audit_brief.md:24-25,37`, `scripts/r3_e2e/unblind_e2e_results.py:12` | Documentation or provenance citations. Audit brief directs humans to archive copies. The script's reference is in its docstring. |

### Repair handoff

- **Current status** — `BLOCKED` on archive-aware readers and existing marker 654. The stop criterion fired before any migration or acceptance-doc edit.
- **What was already done** — Recorded the measured baseline and complete reader sweep. Changed only this task file. Read-only Git diff scoped to the planned paths showed only this file before adding this section.
- **What the next agent must do** — Obtain scope for the affected readers/tests and a valid marker for 654, then carry out the migration and approved docs pass together. The PM owns removal of the 12,759,040-byte `.tmp/negdocs/recall.sqlite` retained after the previous host-policy refusal.
- **What must not be repeated** — Preserve the pending row and checker count. Reuse the baseline command result for these bytes. The single foreground test run belongs after a verified reader and docs delta.

## Acceptance documentation completion report (R-261)

- **Configuration impact** — None. This pass documents merged behavior and edits no runtime setting, profile or code. The runtime configuration audit and test evidence remain in the implementation report below.
- **Step 1** — Documented the 680 carrier guard in the planner contract and linked it from the configuration and prompt guides. Documented the 681 profile-load rule and worker sink in the OCR note and refreshed the ceiling note and note index.
  Documented the 683 configuration, handoff fields and unliftable cap in the configuration and generation guides. Linked the flow from the ADD, always-image and generation-design notes and recorded the scope in R-261.
- **Step 2** — Updated only the approved 680/681/683 markers and the 683 rule-cell sentence. A byte comparison against `HEAD` confirmed **208 dated rows before and after** and the exact three changes.
  Decision 654 remains byte-identical. The row and source commit `34e22178` both specify the Git-ignored local profile as the only application site. Neither establishes a moved path or typo.
- **Step 3** — Ran the canonical project Python `-B -I tools/agent-workflow/decisions_applied.py check --root .`. Exit 1 with `rows from 340: 208; applied 18; pending 189` and `bad 1`. The sole message was ``DECISIONS_INDEX.md:180 decision 654: unresolved `applied:` marker``. The three approved markers resolved.
  Ran a local link and diff check. All **31** unique page/link pairs on edited lines resolved, including Markdown fragments. `git diff --check HEAD` over the planned files passed. `AGENTS.md`, `CLAUDE.md`, `tasks/STATUS.md`, archives and runtime paths matched `HEAD`.
- **Step 4** — Unit and contract tests: ran the canonical project Python `-B .tmp/negdocs/run_reader_tests.py`. It asserted the worktree `src/image_correction/__init__.py` import origin and invoked the canonical `test_slot.py -- <canonical-python> -B -m pytest -q -n 2 -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp=<scratch>/pytest <36 node selectors>`. `TEMP`, `TMP` and `HYPOTHESIS_STORAGE_DIRECTORY` used the same owned run directory under `.tmp/negdocs/`.
  One foreground run, exit 0, **109 passed in 40.17s** across nine modules. Unit coverage used `test_config_key_effect`, `test_r3_audit_nonhook`, `test_r3_memory_hooks_session`, `test_r3_memory_hooks_tools` and `test_warm_pool_config`. Workflow coverage used `test_c7_contract`, `test_question_guard`, `test_recall` and `test_session_context`.
- Ruff formatting, mutations, GPU/model/provider calls and image quality comparison were `not_run` for this docs-only scope. The two-arm experiment is pending under decision 683.

### Character budgets

`tools/agent-workflow/doc_budgets.json` project limits, measured as decoded Unicode characters with normalized newlines. Unlisted paths have no configured budget.

| File | Final characters | Budget |
|---|---:|---:|
| `configs/README.md` | 266,068 | Unlisted |
| `contracts/REQUIREMENT_PLANNER.md` | 41,550 | Unlisted |
| `docs/generation-pipeline.md` | 64,770 | Unlisted |
| `docs/note/N078-generation-pipeline-design.md` | 49,424 | Unlisted |
| `docs/note/R3-CEILING-SWEEP.md` | 7,310 | Unlisted |
| `docs/note/R3-always-image.md` | 12,974 | Unlisted |
| `docs/note/R3-auto-add.md` | 19,950 | Unlisted |
| `docs/note/R3-ocr-readers.md` | 5,476 | Unlisted |
| `docs/note/README.md` | 105,928 | Unlisted |
| `prompts/vlm/requirement-planner.md` | 18,917 | Unlisted |
| `tasks/DECISIONS_INDEX.md` | 62,051 | 35,000 |
| `tasks/REQUIREMENTS.md` | 78,853 | Unlisted |
| `tasks/R3_NEG_FOLD_OCR_TASK.md` | 71,053 | Unlisted |

The decisions index exceeded its limit both before (**61,620 / 35,000**) and after (**62,051 / 35,000**). PM decision pending user review: repair the budget in a separate archive-aware reader task. The checker and SessionStart currently read the live file, so moving pending rows would lose checked and displayed decisions.

### Acceptance handoff

- **Current status** — `REVIEWING`. Approved docs completed locally and left uncommitted.
- **What was already done** — Applied all 12 planned documentation/index edits and recorded the evidence here. The approved markers resolved, links passed and the foreground reader test run passed.
- **What the next agent must do** — Handle the separate archive-aware budget repair and the pre-registered 683 image comparison. PM removes the retained `.tmp/negdocs/recall.sqlite` (12,759,040 bytes).
- **What must not be repeated** — Reuse the recorded reader run and preserve row 654's local-only evidence until a valid repository path is established.

## User decisions (verbatim source: `tasks/DECISIONS_INDEX.md` rows 680, 681, 683)

| Decision | User's words | Required behaviour |
| --- | --- | --- |
| 680 (C21) | "3. Ok nha" (board option A) | A fold/order check whose `taken` entity is not an entity the command targets (`covered_by`) is refused, not folded. Example: "remove the hat" while the checker takes the cat. The cross-segment own-entity positive case (`tests/unit/test_fold_order_check.py:396`) stays accepted. |
| 681 (C30) | "4. OK" (board option A) | An OCR thread count outside the native signed int32 range is refused at profile load with a clear error, never clamped (decision 315). The worker sink uses the shared `wait_limits.bounded_int32` path (`tests/unit/test_sink_caps_round2.py:162`). |
| 683 (C11) | "Có option nha ..." | Reuse of a frozen generation reference bundle when the negation scope is unproven becomes a validated profile option: default refuse (option A), allow = option B, labelled in the run record. No source default: every committed profile states the value; a missing key is refused (S23). The C11 adapter tests (`tests/unit/test_generation_correction_adapter.py:917,945`) get explicit polarity evidence so they test reuse/expiry, not the missing judgment. |

## Known facts

- C21: `src/image_correction/requirement_ledger.py:2188-2212` checks `taken` against all declared entities, independent of `covered_by`; `tests/unit/test_fold_order_check.py:361-364` is the failing node.
- C30: `src/image_correction/ocr_worker_core.py:124-126` hand-rolls a signed C-int refusal and sends the raw profile value; `wait_limits.py:77` is the shared wrapper.
- C11: `auto_reference_stage.py:332,414` and `auto_reference_keywords.py:115,139-144` gate keyword authority; the stage yields `negation_scope_unproven` before reuse/expiry. C09 notes: `tasks/R3_CI_FIX_C09_TASK.md:253-255`.

## Implementation

### Step 0 (decision 336, R-261)

**Unknowns and failure modes**

- **C21:** The checked fold uses every declared entity, so an unrelated entity can satisfy the check. The command-specific boundary is its resolved `covered_by` edges (`requirement_ledger.py:1689–1693,2251–2275`). Some synthetic fixtures declare every visual row a carrier (`tests/support/model_ledger_fixtures.py:21–38`), so a negative fixture must first declare the intended graph explicitly. Repeated text, overlapping spans, mixed valid/foreign `taken`, a target from another command, and wrong-kind carriers can all expose scope errors.
- **C30:** `ocr_settings.py:298–299` divides the configured CPU thread total among workers. A sink check alone can miss an oversized profile total that becomes representable after division. The Surya and Paddle workers load siblings by file path under `-P` and have isolated Python environments. An application package import can break both entry points. A malformed direct worker `init` must also fail before invoking torch.
- **C11:** `auto_reference_keywords.py:115,139–144` can produce a stage-wide failure or a per-entity exclusion. The stage-wide case returns before frozen validation, and a per-entity exclusion can leave no requested keywords. The VLM evidence validator also ties unknown judgments to exclusions (`auto_reference_evidence.py:514–533`). Reuse must retain that judgment, preserve digest and expiry checks, and produce a durable label that describes the actual reuse. The exact changed profile and evidence digests and the quality effect are unmeasured.
- **Execution:** Required profile sweeps may invoke a read-only Git subprocess through `tests/support/tracked_configs.py:18–28`. The brief forbids Git. The required canonical test limiter also owns its slot-state access. Record any existing pin failure separately from task-induced changes.

**Ranked questions for PM review**

1. How should an allowed C11 reuse be represented? Proposed answer: persist `frozen_reused_under_unproven_negation` on actual checked reuse in the correction job evidence and surface it in the generation correction record. Retain the unknown judgment and its acceptance cap. A refused, expired, absent or mismatched bundle gets its observed reason and no reuse label.
2. May the mandated profile and digest test set use its existing read-only Git subprocesses? Proposed answer: permit `git ls-files` through the targeted runner only. Until clarified, keep Git out of the turn, including tests that invoke it transitively. The authorized limiter is the sole access to slot state.
3. Should the order checker still see all candidate entities? Proposed answer: keep the existing parser and independent candidate roster. The parser binds indexes to source spans, and fold admission compares those spans with the particular command's resolved entity carriers. This preserves the ability to report disagreement and avoids changing the order-check wire contract.

**Plan and finish checks**

1. After PM go, record the review pre-mortem for binding and evidence, then turn sibling cases into tracked attempt-1 tests. Review the current call paths and primary sources below. For C21, admit a checked fold only when its existing carrier and verdict checks pass and every `taken` span belongs to an ENTITY explicitly named by that command's resolved `covered_by`. Preserve the empty-`taken` and flag-only behavior, supported cross-segment positives, and negative obligations.
2. For C30, validate the OCR-specific `ocr.resources.cpu_threads` setting at profile load as a strict integer in `[1, 2147483647]` before worker division, with an error naming the key and range. Use the shared `wait_limits.INT32_MAX` and `bounded_int32` at the worker boundary, with a refusal before conversion for any out-of-range init; reuse the existing sibling-by-path loading pattern for the stdlib-only helper. Exercise both real worker bootstrap paths with a labelled torch double.
3. For C11, add required `correction.references.frozen_reuse_unproven_negation` to `CorrectionReferenceSettings` with values `refuse` and `allow`. Explicitly declare `refuse` in all committed correction-reference profiles and examples. Resolve overlay cases against their bases. At the automatic reference stage, handle global and per-entity unknown cases through the existing frozen admission boundary. Under `allow`, rebind eligible frozen keyword rows to current structured ledger IDs and query/facets under existing limits. Carry unknown scope as evidence and restrict reuse to the bound frozen input. Explicit negation, removals, count-zero, explicit-reference precedence, verification, owner/job/ledger/request/destination binding, expiry, reference budgets and live-retrieval admission still apply. Save and read back the label through the ordinary correction job and generation outcome paths. Supply matching structured polarity in the reuse and expiry fixtures before hashing their ledger and bundle.
4. Run one foreground targeted baseline through `.tmp/negfold/run.ps1`, the canonical `.venv` and root `test_slot.py`. Assert import origin, set project-local scratch/TEMP/TMP and pytest basetemp, and use `-n 2 -p no:cacheprovider` with a limiter wait allowance of at least 90 minutes. Include `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest pins and changed-module importers. Quote the outcome counts for all four previously failing nodes across the three clusters. Kill 3–10 changed-line mutants using focused limiter-gated scratch runs, then run Ruff check, `ruff format --check`, flake8 and mypy on changed files. Record the exact commands, outputs, skips and configuration audit. Review the full delta against the rubric, remove owned `.tmp/negfold` scratch and leave the change uncommitted. PM owns the separate, pre-registered Codex image-tool and FLUX.2 Klein comparison under both policies from decision 683.

**Class sweep and attempt-1 tests**

| Cluster | Paths and planned disposition | Tracked checks |
| --- | --- | --- |
| C21 | `requirement_ledger.py:1328–1343,1689–1693` validates and resolves carrier edges. `:2251–2275` is the `taken` membership change. `:2278–2334` is the common fold gate and fragment provenance. `:2351–2390` keeps the global roster for independent comparison. `fold_order_check.py:248–256` retains index uniqueness/range and exact span mapping. `requirement_ledger.py:1925–1939,2030` handles text carriers with no `taken` consumer. | Update `test_fold_order_check.py` with explicit carrier graphs for same- and cross-segment foreign entities, same- and cross-segment own entities, mixed lists, wrong-kind carriers and same text at distinct spans. Keep `test_structural_case[cross-segment-own-entity]`. Hypothesis varies entity spans, target sets, checker subsets and segment placement over valid flag-only fixtures, asserting that a checked fold occurs exactly when `taken` is a subset of this command's entity carriers, and that a refusal keeps the event and its negative obligations. Keep the existing parser refusal tests. |
| C30 | `config.py:6430–6475` declares the OCR profile shape. `ocr_settings.py:86–149,298–302` owns service validation and per-worker division. `ocr_supervisor.py:401,564` and `ocr_environment.py:107–108` feed the wire and OMP/MKL values. `ocr_worker_core.py:76–82,124–126` owns init refusal and the torch sink. Native thread sibling ledger `test_sink_caps_round2.py:183–198` lists DINO, editor, Gemma, OCR and Qwen; source also has bounded SAM3 and Qwen3-VL embedding calls. Existing bounded socket/backlog, VLM concurrency, SQLite timeout and native `islice` boundaries have separate contracts and stay out of the OCR refusal change. | `test_ocr_settings.py` tests named load refusal for missing, `0`, `-1`, `2147483648`, boolean and non-integer input, and admission at `1` and `2147483647` without native execution at that maximum. A non-default thread total gives the expected per-worker value in both init and OMP/MKL env. `test_ocr_worker_core.py` and the two entry-point paths assert unchanged valid delivery and no torch call on invalid init. Keep `test_every_torch_thread_count_goes_through_the_c_int_cap`. |
| C11 | `generation_pipeline.py:1034–1046,5429–5446,5488–5510` owns frozen handoff and withholding. `generation_correction.py:264–316,346–405` rebinds incoming material and reads actual durable use. `correction_gate.py:1354` supplies the prior bundle to the stage. `auto_reference_stage.py:414–469,608–635,771–805` owns keyword admission, evidence and frozen checks. `auto_reference_evidence.py:514–533` validates the judgment-to-outcome relation. Keep generation resume's own verification path (`generation_pipeline.py:4626–4627`) outside correction reuse. | `test_auto_reference_config.py` tests missing, null and unknown policy refusal and explicit committed-profile values. `test_auto_reference_stage.py` covers the same bound fixture under `refuse` and `allow`, both forms of unknown, known negation, missing material, expiry at the boundary, mismatch and explicit-reference precedence, with no replacement lookup or download. `test_generation_correction_adapter.py` keeps the two structured-polarity regressions at original lines 917 and 945, then checks actual opt-in reuse and durable label/cap readback, including absent labels for proven reuse and refused bundles. Add evidence validation coverage for a forged label or mismatched job/bundle. |

The four baseline failures are indexed in `R3_CI_TRIAGE_93_TASK.md:173–177,238–241,292–295`. This turn uses that CI evidence and source inspection. Local outcomes, mutant kills, and lint/type checks are `not_run` at the plan gate.

### Configuration impact

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
| --- | --- | --- | --- | --- | --- |
| Frozen-reference reuse with unproven negation | `CorrectionReferenceSettings` → `correction.references.frozen_reuse_unproven_negation` | Required `refuse` / `allow`, no source default | `configs/dev.yaml`, `configs/linux-h200.yaml`, and each committed correction-reference example/composition. Source scan found 14 `negation_judgement` declarations, including 2 negation overlays. Confirm the complete resolved profile inventory in build. | Compare actual frozen reuse and persisted evidence under both values. Refuse missing, null and unknown settings. | Policy values configurable. Evidence label and closed failure codes protocol-bound. |
| CPU thread total and worker delivery | `config.OcrSettings.resources` (`ResourceSettings.cpu_threads`), validated on the OCR-owned load path | Strict positive integer, signed int32 width checked before division. Worker init enforces the same native width before the shared conversion. | Seven `configs/services/ocr*.example.yaml` files expose `ocr`, with the existing resource values. | Override a valid total and assert its effect on per-worker init, env and torch-double input. Refuse missing, malformed and out-of-range values. | Thread total configurable. `INT32_MAX`, count lower bound and worker refusal code protocol-bound. |
| Command-target binding | Resolved ledger `covered_by` and order verdict | Each taken span must belong to an entity resolved from that command's explicit carrier edges. | Planner fixture payloads, no deployment setting. | Hypothesis invariant and named structural regressions above. | Binding rule and requirement kind protocol-bound. Fixture text and values test-only. |

The scope changes no model, provider, path, device/dtype, memory, worker count, batch, geometry, inference parameter, retry, deadline, directory or lifecycle setting. Build records final audit coverage and literal inventory on the actual diff. PM owns updates to ignored local profiles before any live run.

### Research required before code

- Verify installed release and native integer argument contract for each pinned OCR torch runtime using available installed source or existing primary-source evidence. Verify the shared helper can load under both reader launchers using the owned stdlib import path. Use a labelled double for observed sink delivery.
- Check installed Pydantic's required `Literal` field and validator/error behavior, the profile composition path, and the evidence readers/validators that consume the reuse record. Confirm the installed Hypothesis and `ci` profile behavior before the property run.

### Research evidence

| Question | Source and version | Read raw or summary | Finding | Class |
| --- | --- | --- | --- | --- |
| What is bound by the current fold? | Worktree `requirement_ledger.py:2251–2275`, `fold_order_check.py:248–256` | Raw source | Parser maps candidate indexes to spans. Fold admission checks all declared ENTITY spans. The proposed change uses resolved command-specific edges at admission. | Source-verified |
| Where is the OCR value consumed? | Worktree `ocr_settings.py:298–302`, `ocr_supervisor.py:401,564`, `ocr_worker_core.py:124–126`, `wait_limits.py:69–80`, worker launchers | Raw source | The profile total is divided before delivery. The worker checks the resulting count and sends it directly. The shared conversion is stdlib-only and caps above the native maximum. | Source-verified |
| Where does unproven scope block reuse? | Worktree `auto_reference_keywords.py:115,139–144`, `auto_reference_stage.py:445–469,771–805`, `auto_reference_evidence.py:514–533` | Raw source | Global failure returns early, and per-item exclusion can leave no requested rows. Frozen admission and evidence validation have independent guards. | Source-verified |
| Which external releases apply? | Canonical `.venv` package metadata, installed Torch `include/ATen/Parallel.h:18`, both `requirements-ocr-*.txt`, `tests/conftest.py:47–49` | Raw source and installed metadata | Pydantic 2.13.5, Hypothesis 6.168.3 and Torch 2.14.0+cu130. OCR pins Torch 2.14.0 and the installed header declares `void set_num_threads(int)`. The `ci` Hypothesis profile is derandomized. | Source-verified |
| Do the configuration and worker interfaces behave as required? | Final delta, `test_auto_reference_config.py`, `test_ocr_settings.py`, `test_ocr_worker_core.py` | Unit and labelled contract results | Required Pydantic policy and named OCR refusal verified. Both isolated worker loaders delivered valid counts to a torch double. Native execution is `not_run`. | Experiment |

### Pins

For every changed profile digest or evidence pin, retain the baseline digest, the candidate digest and the exact canonical input bytes or their reproducible capture and field diff. In owned scratch, invert only the suspected hunk and recompute through the same production hashing input and canonicalizer. Require the inverse bytes to equal the old input byte-for-byte and reproduce the old hash, then reapply and reproduce the candidate bytes/hash. If validation requires a paired inverse to load the same historical input, itemize it and demonstrate which hunk changed the hashed bytes. Keep historical reviewed authorizations at their approved identities and report a baseline mismatch or failed inverse as unresolved. No bulk refresh and no root `runs/` evidence reads.

## Steps

1. PM approved the Step 0 policy label, unchanged order candidate roster and read-only Git subprocesses within the required tests. The binding invariant is exact command-specific entity span membership and exact frozen-bundle identity before any scoped exception.
   Local source evidence: the canonical venv carries Pydantic 2.13.5, Hypothesis 6.168.3 and Torch 2.14.0+cu130. Both OCR requirements pin Torch 2.14.0. Its installed `torch/include/ATen/Parallel.h:18` declares `void set_num_threads(int)`. Native execution at the range boundary remains outside this task.
2. C21 now tests checker spans against the command's resolved ENTITY carriers. C30 validates the total at the typed OCR profile boundary and routes validated worker counts through the shared standard-library helper.
   C11 limits the opt-in to frozen matched rows with current bound queries. Only successful admission produces the label. The durable adapter verifies its ledger and bundle digests and requires an acceptance cap. The policy has an explicit value in 16 profile blocks.
3. The foreground run passed the four original nodes. Fixed the new OCR profile fixture location, the missing-key assertion and the bounded parser inventory entry. Made the public OCR load error include the exact key and range.
   The follow-up ran the changed coverage and original regressions. Five scratch mutants each failed the intended assertion. Ruff, flake8 and mypy passed on their scoped files.
4. Finished the self-review and removed the owned scratch tree, including the copied pre-mortem.
   Cleanup removed 210,723,545 bytes across 570 files and unlinked one synthetic test junction without recursing through it.

### Gemini pre-mortem dispositions

| Row | Attempt-1 tracked coverage or rejection |
| --- | --- |
| IB-01/02/05/06/07, NQ-06 | `test_fold_order_check.py::test_taken_must_be_this_commands_exact_entity_carrier` covers attribute, identical and overlapping spans, sibling-command targets and mixed lists, with the negative obligation retained. |
| IB-03/04 | `test_structural_case[cross-segment-own-entity]`, `[cross-segment-taken-entity]` and `test_taken_binding_is_exactly_the_command_carrier_subset` use explicit carrier graphs and vary segment placement. |
| IB-08 | Existing `test_the_parser_refuses_the_whole_reply_on_any_structural_violation` includes duplicate, out-of-range and malformed indexes. |
| IB-09 | Reject cross-ledger ID rewriting. `generation_correction.py:293–301` and `auto_reference_stage.py:822–841` require the exact ledger digest. The frozen admission test's foreign ledger case proves the refusal even when a requirement ID matches. |
| IB-10 | Reject relaxed matching of different requests. `auto_reference_stage.py:842–850` compares exact query and facet tuples already produced by extraction and the bundle contract. The foreign-query case proves the refusal and no fallback. |
| NQ-01 | `test_allow_keeps_known_negative_when_another_ledger_item_is_unproven` and the VLM negated case of `test_frozen_reuse_keeps_the_vlm_judgment_and_cap` cover structured and judged negation. |
| NQ-02/03 | `test_auto_reference_keywords.py::test_a_removed_entity_never_yields_a_keyword_neg_02` and `test_a_zero_count_yields_no_keyword` exercise the frozen whitelist alongside the original route. |
| NQ-04/05 | `test_correction_negation_judgement.py::test_frozen_reuse_keeps_the_vlm_judgment_and_cap` checks mixed verdicts under refusal and one failed judge call under allow, with exactly one replayed result and no lookup. |
| NQ-07 | Reject promotion of a structurally unsupported query. `auto_reference_keywords.py:89–196,261–311` requires `query.supported` and binds the source span and applicability. The eligible counterpart has a matched outcome in `test_frozen_policy_controls_reuse_under_global_unknown`. |
| NQ-08, EF-07/09 | `test_frozen_policy_controls_reuse_under_global_unknown` checks the exact matched ID, bound bundle, cap, no retrieval failure, round-tripped evidence and rejection of a forged label. The VLM unknown and failure cases both preserve the recorded judgment through serialization. |
| EF-01/02/03 | `test_generation_correction_adapter.py::test_frozen_opt_in_label_follows_verified_durable_reuse` covers absent, unknown accepted, and proven accepted material across correction artifact readback and generation reporting. |
| EF-04/05/06, FP-04/05/07/08 | `test_auto_reference_frozen_bundle.py::test_allow_still_checks_frozen_admission` checks wrong job, principal, request and ledger, exact expiry, absent bundle, wrong query, naive clock, cancellation and explicit-reference precedence. Each refused case checks no label, lookup or audit. |
| EF-08 | Existing generation adapter withholding and unverified-bundle rejection tests exercise the unchanged mandatory verification check before the stage gets the bundle. |
| CF-01/02/03/04/07 | `test_auto_reference_config.py` checks missing, null, unknown and wrongly typed values, the committed full profiles and four correction-reference overlays. The resolved overlay needs a value, which may be inherited. |
| CF-05/06/08, PP-01 | `test_ocr_settings.py::test_native_cpu_thread_count_is_required_and_refused_at_load` covers both invalid boundaries and missing/malformed values with two workers, including overflow that would fit after division. |
| PP-02 | Accept the no-clamping rule and test pre-conversion refusal. Reject the suggested `invalid_config` code because the existing protocol at `ocr_worker_wire.py:35–49` only admits `setup_refused` for this boundary. |
| PP-03/04/06, FP-06 | `test_ocr_worker_core.py` exercises boolean and overflow init, both isolated launchers, exact boundaries through a labelled torch double and a malformed frame returning `setup_refused` with exit 3. |
| PP-05 | Reject the suggested clamp. `ocr_settings.py:145–146` refuses profiles with fewer CPU threads than workers at the service boundary. `test_ocr_refuses_fewer_native_threads_than_workers` and the thread override test cover both outcomes. |
| PP-07 | Existing `test_die_with_parent_is_left_to_the_job_object_off_linux` covers the worker's Windows branch. Parent-process ownership is outside the changed path at `ocr_worker_core.py:228`. |
| PP-08 | `test_worker_thread_override_matches_environment_and_init` checks total 10 divided across 3 workers in init and both native environment fields. |
| PP-09 | Reject changing the shared conversion helper's unrelated negative domain. `wait_limits.py:77–80` deliberately implements only an upper conversion. The changed worker path tests rejection before invoking the helper. |
| PP-10, FP-01/02/03 | Existing `test_fold_order_check.py` tracked protocol-bound, malformed-reply, timeout and structural depiction/unsure cases cover these unchanged guards. Empty `taken` remains the valid subset interpretation approved in Step 0. |

### Sonnet QA fix plan and pre-edit class audit (R-261)

- **Step 0:** The approved task plan covers the three decisions. This QA round checks missing sibling initialization, cap vocabulary drift, forged evidence, repeat-span binding and configuration identity. No unresolved product choice. Add the forged-record regression first and measure the before/after result. Apply the review fixes together, then run the required targeted CPU suite, static checks and scratch mutants.
- **Loader class:** The `scripts/`, `src/`, `tests/` and `tools/` scan found `scripts/r3_ocr/ocr_reader_probe.py:50` missing `wait_limits`. `src/image_correction/ocr_worker_paddle.py:32`, `ocr_worker_surya.py:32` and `tests/support/fake_ocr_worker.py:34` load it first. The ordered loops at `tests/unit/test_ocr_device_admission.py:30` and `test_ocr_worker_core.py:22,172` likewise name it before core. Remaining occurrences are comments, inventory references or module lookups. Core reads bare stdlib sibling modules at import (`ocr_worker_core.py:24–25`), so package imports are outside this bootstrap contract. Add a source regression spanning all four trees and exercise the reader probe itself with clean module state.
- **Cap class:** The inventory at `tests/unit/test_generation_correction_skip.py:207–221` scans `vars(pipeline)` and explicitly adds `generation_references.CAP_REASONS`, `IDENTITY_UNREFERENCED` and the named pipeline/planner cases. The only `from ... import CAP_*` imports populating the scanned pipeline namespace are `generation_pipeline.py:78` (`CAP_REASON_NEGATION_SCOPE`, classify unliftable) and `:154` (`CAP_REFERENCE_SEND_DROPPED`, already unliftable). `generation_pipeline.py:5365` skips only for `not_passed` and the exact capped verdict. Its pass guard at `:1413–1441` refuses every job cap and every correction claim cap. `generation_correction.py:411` also refuses a capped correction outcome. The negation cap describes an unresolved obligation on frozen input, even when reuse is explicitly allowed, so a correction cannot lift it. The cap currently originates in correction evidence (`auto_reference_evidence.py:800–805`); the explicit skip classification also covers a future generation job carrying it.
- **Evidence class:** `auto_reference_stage.py:445–501` is the sole writer of a frozen opt-in attempt after unproven negation. `_use_frozen` at `:819–856` can refuse absent, mismatched identity/query, naive clock or expired material. The unmarked failed-judgement shape must require the original negation failure. A refused opt-in attempt needs its own marker, an unproven exclusion, a closed frozen-admission reason and no bundle. Successful opt-in keeps the existing matched-ID and bound-bundle checks.
- **Configuration impact:** The existing template rows remain applicable. This round changes the consumption of `CorrectionReferenceSettings.frozen_reuse_unproven_negation`, the `correct_when` skip policy for the classified cap, and loader wiring for the previously validated `OcrSettings.resources.cpu_threads`. All 16 policy declarations get comment placement only. Evidence control fields and failure codes are protocol-bound. No new deployment knob or affected model, provider, topology, timeout, path or lifecycle value.
- **Research evidence:** Raw project sources above establish the cap/pass and frozen-admission behavior. The stdlib import loader contract is evidenced by the registered sibling objects and `exec_module` in both isolated launchers and the reader probe. Pydantic `Field(strict=True, exclude_if=...)` is the installed 2.13.5 interface already used for the existing success marker above.

## Completion report

- **Work completed:** Decisions 680, 681 and 683 are implemented. The 53 pre-mortem rows have tracked coverage or a recorded disposition. The literal inventory refreshed 28 `config.py` rows and one `auto_reference_stage.py` row using the scanner's normalized source SHA-256. The bounded JSON parser remains the same call with its owning function and evidence description updated.
- **Foreground CPU run:** `.\.tmp\negfold\run.ps1`, canonical `.venv`, root `test_slot.py`, `-n 2 -p no:cacheprovider`, worktree `src` origin asserted. The limiter waits without a deadline. The 32-file selection included correction/fold/OCR behavioral suites, profile and key-effect tests, evidence hash scopes, JSON depth, digest pins, importers and literal inventory. Exit 1, **1,656 passed, 11 failed, 1 warning in 516.54 s**. Four original regressions passed. Of the failed nodes, nine concerned the new fixture/assertion or parser inventory, and two matched recorded CI failures.
- **CPU follow-up:** `.\.tmp\negfold\verify.ps1` used the same limiter and pytest options over the changed checks and original regressions. Exit 0, **467 passed, 0 failures/errors/skips in 80.95 s**. The original regressions passed **4/4**, comprising cross-segment foreign target refusal, the OCR native-sink guard, and both adapter reuse/expiry nodes. The cross-segment own-target control and the Hypothesis carrier subset property also passed. `tests/conftest.py:47–49` registers and loads derandomized `ci`.
- **Mutants:** `.\.tmp\negfold\mutants.ps1 fold-global-roster reuse-policy-inverted reuse-expiry-skipped reuse-cap-lost`, then `.\.tmp\negfold\mutants.ps1 ocr-loss-of-int32-upper identity`. Each mutant ran one test through the limiter with only the mutated module copied and its import origin asserted. **5/5 killed**. The assertions detected an extra fold, missing opt-in reuse, admitted expired reuse, a missing negation cap and an accepted OCR overflow respectively.
- **Static checks:** `.\.tmp\negfold\format.ps1 lint` → `All checks passed!`; `.\.tmp\negfold\format.ps1 check` → `22 files already formatted`; `.\.tmp\negfold\format.ps1 flake` → exit 0, no output; `.\.tmp\negfold\format.ps1 mypy` → `Success: no issues found in 11 source files`.
- **Pins:** No profile or evidence pin was refreshed. C16 off-mode gate bytes produced `4fa370fcb445…` against `49c757a31598…`. C12 `linux-h200+arm412` produced `3af14c14ba25…` against `1e96838d76a4…`. Both match the prior CI observations in `R3_CI_TRIAGE_93_TASK.md:30,34`. The optional active profile identity probe used production `runtime_settings_identity_payload` and `reviewed_authorizations._canonical_json`. Removing only the enabled policy field recovered **85,884** refusal bytes exactly, SHA-256 `a132192ed8502e076d8e841dd51d479bb1b749af658a3b7355086dc685138759`. Reapplying it recovered **85,925** allow bytes exactly, SHA-256 `eb9396e2862dc9f4d431b4bb152c8d21d7c670fae3539505d6f6a9275049a0a1`. Preserving the behavior-equivalent refusal projection keeps the policy explicit in the reconstructable profile.
- **Review and remaining:** Self-reviewed exact carrier membership, retention of negative obligations, OCR type/range and wire rejection, no retrieval fallback, label and cap binding, profile inventory and compatibility. The two pre-existing pin mismatches remain open with their assigned owners. GPU, cloud, quality and latency evaluation are `not_run` under this brief. No Git operation was run directly. Changes remain uncommitted.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
| --- | --- | --- | --- | --- | --- |
| Fold admission | Resolved command `covered_by` and checker verdict | Every `taken` span is in the explicit ENTITY carrier set for this command. The flag-only baseline and retained negatives are checked. | Structured planner/checker fixtures | `test_taken_binding_is_exactly_the_command_carrier_subset`, structural foreign/own pair and exact-span siblings passed. | Protocol-bound identity and kind. Synthetic spans and readings test-only. |
| OCR native threads | `ocr.resources.cpu_threads` in `config.OcrSettings` | Strict integer in `[1, 2147483647]` at profile load. The wire and direct worker guard refuse invalid values before the shared native conversion. | All seven `configs/services/ocr*.example.yaml` load. | `test_worker_thread_override_matches_environment_and_init`, `test_native_cpu_thread_count_is_required_and_refused_at_load`, exact endpoint load and labelled torch-double checks passed. | Configurable count. Range, refusal vocabulary and wire keys protocol-bound. |
| Frozen reuse under unproven negation | `correction.references.frozen_reuse_unproven_negation` | Required exact `refuse` / `allow` value. Reuse needs matching frozen material with unresolved polarity and existing guards. The stored label requires matched IDs, bundle identity and the acceptance cap. | 12 full profile blocks and 4 overlays explicitly state `refuse`. | `test_frozen_policy_controls_reuse_under_global_unknown`, VLM judgement cases, durable reuse round trip and missing/null/unknown setting refusals passed. | Policy configurable. The evidence field, cap, matched status and refusal codes are protocol-bound. Old evidence omits the optional reuse record. |

No model/provider, path/device/dtype, resource topology, batch, geometry, inference, timeout, retry, cache or lifecycle value changes. The tests used synthetic data and labelled doubles for provider/runtime behavior. The installed Torch header verified the native signature; real native execution at the maximum is `not_run`.

### Sonnet QA fix details

1. The forged record reproduced acceptance before the fix (`test_failed_negation_refuses_unmarked_frozen_failure`, 1 failed with “DID NOT RAISE”). The loader class sweep and cap provenance were recorded above before runtime edits.
   The reader probe now registers both sibling files before loading core. The scanner checks direct calls and ordered name sequences across the four source trees. The probe test removes all three bare module names before exercising the real loader.
2. The correction skip vocabulary now classifies `CAP_REASON_NEGATION_SCOPE` as unliftable. The skip-table case requires the exact capped verdict. Refused opt-in reuse records `frozen_reuse_refused_under_unproven_negation` only after a frozen admission failure and preserves the specific reason. The validator requires an unproven exclusion and one of the five frozen admission reasons. Existing bundle/failure mutual exclusion keeps that marker off admitted bundles.
   The 16 YAML declarations have an adjacent policy comment. The block comment about VLM negation judgement remains attached to its original key. The fold fixture uses a second occurrence of `hat` for the equal-text case and `scarf` for the sibling command.
3. Canonical venv Ruff and flake8 passed on all ten changed Python files. `ruff format --check` printed `10 files already formatted`, followed by `1 file already formatted` for each of three test-file deltas. Scoped mypy on the three runtime modules and the reader probe printed `Success: no issues found in 4 source files`.
   Strict mypy on the six test files with `MYPYPATH=src --follow-imports=silent` still reports 11 diagnostics on untouched lines in `test_ocr_live_round.py`, `test_fold_order_check.py` and `test_correction_negation_judgement.py`. The repository's default mypy target is `src/image_correction`.
4. The foreground CPU run returned **3,205 passed, 5 failed, 3 skipped, 1 warning in 1,750.07 s**. The failed scanner matched a configuration inventory tuple. Its delta restricts sequence checks to iteration operands. Two literal-table failures shared the unchanged cloud placement table's whole-module fingerprint. The delta updated that single fingerprint to `9a2d6b7d…`.
   The five-node follow-up passed **5/5 in 35.05 s**. It covered the loader sweep, both literal-table rules, the negation cap row and the identical-span fixture. The broader run passed the clean-module reader probe, forged-record rejection, opt-in and refusal VLM records, cap vocabulary and both OCR thread tests.

**Verification commands and outcomes**

- Foreground CPU suite `& ./.tmp/negfix/target.ps1`. The canonical `.venv/Scripts/python.exe -B` invoked the root `tools/agent-workflow/test_slot.py -- <interpreter> -B -m pytest -q -n 2 -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp <worktree>/.tmp/negfix/target`. Selection included `test_config.py`, key effect, evidence hash scopes, JSON depth, historical digest pins, CPU import graph, no lazy test imports, the OCR and auto-reference families, fold order and ledger fold, correction skip/adapter/caps/stage, negation judgement, native sink, literal tables and the scratch profile check. Hypothesis storage and temp directories were under `.tmp/negfix/`. The OCR symlink cases skipped for missing account privilege and one fork-inheritance case skipped on Windows.
- Before/after forgery check. The initial isolated `test_failed_negation_refuses_unmarked_frozen_failure` accepted the forged record and failed with `DID NOT RAISE`. The same tracked test passed in the foreground suite.
- Delta `& ./.tmp/negfix/run.ps1 -Run delta -Selection <five exact nodes>` through the same limiter and options. Nodes were `test_by_path_core_loaders_register_wait_limits_first`, `test_every_literal_table_has_a_reviewed_row`, `test_no_row_outlives_its_table`, `test_the_skip_rule_table[frozen_negation_scope_cannot_be_lifted]` and `test_taken_must_be_this_commands_exact_entity_carrier[identical]`.
- Scratch mutations `& ./.tmp/negfix/mutants.ps1`. **3/3 killed** through the limiter. Omitting the probe sibling produced `KeyError: 'wait_limits'` (1.42 s). Removing the cap from the skip allowlist produced the vocabulary assertion (5.09 s). Restoring unmarked relaxation produced `DID NOT RAISE` (5.67 s).
- The comment-only inverse yielded equal parsed values in all 16 YAML blocks. Canonical runtime identity bytes before and after were equal for `dev.yaml` (84,891 bytes, `e9a75a1ccf71082b9709bf21cdabc7f9899a9cdc0775704ed726fc144569f4cc`) and `linux-h200.yaml` (59,158 bytes, `b7b9224ab434542f96554f535ceefcf097ac6ae226599fb487ec7b3d4eba4472`).
- Residual pin failures match recorded C16 (`4fa370fcb445…` versus `49c757a31598…`) and C12 linux-h200+arm412 (`3af14c14ba25…` versus `1e96838d76a4…`). Four Git-backed profile nodes were deselected. An existing `test_config.py` all-profile node used a read-only Git subprocess under the recorded Step 0 exception. The worker issued no Git command. GPU, model, provider, quality and latency measurements are `not_run`.
- Removed 8,581 files and 406,661,314 bytes from `.tmp/negfix/`. The foreground, follow-up and mutant processes exited. Changes are uncommitted.

**P3-2 behavior:** `auto_reference_keywords.py:284` applies to both policy values. Query extraction now refuses negative, empty, reversed and overlong spans before slicing. A span that previously matched its excerpt only because Python clipped it can now produce `query_unsupported` or remain excluded by the negation gate. The change is a fail-closed source-span check.

**P3-4 ceiling registry handoff**

| Source | Comparison value | Proposed class and reason |
| --- | --- | --- |
| `src/image_correction/config.py:6488` | `1 <= threads <= INT32_MAX` (2,147,483,647) | Protocol-bound. Positive native signed int32 thread count at profile load, before worker division. |
| `src/image_correction/ocr_worker_core.py:84` | `1 <= config["cpu_threads"] <= wait_limits.INT32_MAX` | Protocol-bound. The worker init frame must carry a positive count representable by the native sink. |
| `src/image_correction/ocr_worker_core.py:125` | `1 <= threads <= wait_limits.INT32_MAX` | Protocol-bound. Direct worker entry validates the same count before conversion and the native call. |
| `src/image_correction/auto_reference_keywords.py:284` | `0 <= start < end <= len(original.raw_content)` | Protocol-bound. Exact nonempty offsets inside the recorded prompt are required before excerpt comparison. |

The ceiling registry is owned by the C10 branch. Its ratchet is `not_run` in this QA round.

### Sonnet QA configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
| --- | --- | --- | --- | --- | --- |
| Frozen reference admission after unproven negation | `correction.references.frozen_reuse_unproven_negation` | Required `refuse` or `allow`. Actual refused opt-in needs an unproven exclusion and an enumerated frozen admission failure. Unmarked failed judgement requires the original negation failure. | All 16 existing declarations | `test_frozen_policy_controls_reuse_under_global_unknown`, `test_failed_negation_marks_only_the_opt_in_frozen_refusal`, `test_failed_negation_refuses_unmarked_frozen_failure`, `test_invalid_frozen_reuse_policy_is_refused`, `test_frozen_reuse_policy_has_no_source_default` | Policy configurable. Record marker, omission of false marker, errors and failure codes protocol-bound. |
| Generation correction admission | `generation_pipeline.correction.correct_when` | `not_passed` skips an unverified candidate only if the verdict contains exactly the allowed caps and absence reasons. `always` still runs. | Existing generation correction profiles | `test_the_skip_rule_table` covers the negation cap and inconsistent/unknown reasons. `test_always_still_corrects_a_capped_job_and_it_still_never_passes` covers the override. | Policy configurable. Cap token and classification protocol-bound. |
| OCR worker bootstrap and native count | `ocr.resources.cpu_threads` | Two bare sibling modules must already be registered when core executes. The count checks retain the positive int32 bounds at load and sink. | Existing OCR service profiles | `test_by_path_core_loaders_register_wait_limits_first`, `test_reader_probe_loads_worker_core_without_preloaded_siblings`, `test_worker_thread_override_matches_environment_and_init`, `test_native_cpu_thread_count_is_required_and_refused_at_load` | Thread count configurable. Module identifiers and native bound protocol-bound. |
| Fold entity and source-span binding | Checker and ledger source offsets | Command-specific exact entity carrier membership. Equal text at another span gives no authority. `_query` also bounds source spans before slicing. | Structured fold fixtures | `test_taken_must_be_this_commands_exact_entity_carrier[identical]` and `test_taken_binding_is_exactly_the_command_carrier_subset` passed. Source inspection covered the span bound. | Offset semantics and refusal protocol-bound. Hat and scarf fixture text test-only. |

## Handoff

- **Current status:** `REVIEWING`. The Sonnet QA delta is ready for review.
- **What was already done:** Fixed the OCR loader class, the unliftable cap classification, the forged evidence path, comment placement and equal-text fixture. Verified the five-node delta, three mutants and two profile identities.
- **What the next agent must do:** Review the uncommitted delta. Keep C12 and C16 with their pin owners and hand the four ceiling comparison rows to the C10 registry owner. Live quality comparison requires separate authorization.
- **What must not be repeated:** Keep the measured C12 and C16 pin values for their owning tasks. The completed foreground suite and original baseline mutants are reusable evidence for this delta review.

## Worker completion

- [x] Changes: Implemented C21, C30 and C11, with explicit refusal profiles, attempt-1 tests, and parser/literal inventory updates.
- [x] Checks: Four original nodes passed in both CPU runs, 467 follow-up tests passed, five mutants were killed, and all named static checks passed.
- [x] Cleanup: Build processes exited. Removed and verified absence of `.tmp/negfold`, including `premortem.md`. Removed 210,723,545 scratch bytes and one test junction.
- [x] Remaining: PM review, two previously recorded CI pin discrepancies with separate owners and the separately authorized live comparison.
