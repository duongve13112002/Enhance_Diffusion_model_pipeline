# N075: Automatic-mode human gate map

## Identification

- Owner: R3-AUTO-MODE
- Created: 2026-10-09; corrected 2026-10-09 (R3-AUTO-MODE a1: citations re-verified, omitted gates added, open questions closed)
- Status: source inspection (pre-change line numbers, worktree at R3-AUTO-MODE start) plus the disposition implemented in `src/image_correction/automatic_review.py`. Verification status of the implementation: see [tasks/archive/closed-20261231/R3_AUTO_MODE_TASK.md](../../tasks/archive/closed-20261231/R3_AUTO_MODE_TASK.md).
- Question: which production correction-job gates wait for a human or settle as review, and what automatic disposition applies?

## Purpose and sources

Supports R-070 to R-075, R-160, R-163 and decisions 148, 153b, 180a, 190a, 191d, 192, 195, 196, 199d, 202a, 202d. Scope: production planning, support assembly, candidate coordination and final gating. Evaluation and replay reviewer machinery is excluded unless it controls a production job.

Evidence tags: **[CI]** code inspection, **[DOC]** requirement or decision text. Line numbers are pre-change. The implemented, authoritative inventory (G01-G39 plus out-of-allowlist H01-H04, with test names) is the gate table in the task file; the allowlist is `AUTOMATIC_GATES` in `automatic_review.py`.

## Correction record

An independent review (`.tmp/pm-input/n075-review-gemini-20261009.md`, PM-triaged) found the first version wrong in four citations and silent on more than 20 human exits. Corrections:

| First-version gate | Defect | Corrected citation and content |
|---|---|---|
| G01 plan review | `correction_runtime.py:680,789` and `correction_jobs.py:626` are the reviewed-fork import and `create_job` checks, not the production path | Planning ends in `AWAITING_PLAN_REVIEW` at `correction_runtime.py:1181-1210` (`reviewed_replay_required`); execution requires it at `:1202-1206`. Implemented as G03 (mint) |
| G06 protected evidence | `candidate_coordinator.py:844-871` holds relation attestation, composite evidence and final count, not protected evidence | `protected_evidence_incomplete` is `support_assembly.py:653-655` and `:674-675`; attestation only through `correction_review_operator.py:523-555`. Implemented as G28. The coordinator lines are G16, G17, G21 |
| G08 global structure | `candidate_coordinator.py:716-746` and `result_gate.py:132-223` hold relation, ADD-count and generic gate logic, not structural metrics | The global path is `support_assembly.py:692-694` (`global_evidence_missing`) plus the structural inventory of R3-SEMANTIC-DEFAULT; the coordinator rule is G18-G20. `result_gate.py` is mode-free |
| G10 reference authority | `auto_reference_access.py:64,284` are a dataclass field and an argument | The gates are `support_assembly.py:1445-1529` and `auto_reference_execution.py:70-115`. Unchanged hard refusals (G34) |

## Gate map (first-version rows, re-mapped)

| N075 gate | Pre-change location [CI] | Implemented gate and disposition |
|---|---|---|
| G01 plan review | `correction_runtime.py:1181-1210` | G03: the runtime mints a bounded per-job authorization (same validated record and store path as a human grant, actor `automatic-mode`) and proceeds. Never covers anything an operator cannot grant |
| G02 placement / ADD | `support_assembly.py:692-728`; `audit_service.py:446-463,550`; `auto_reference_synthesis.py:739` | G02 (ADD parent) and G31 (placement region): terminal `FAILED`, no publication. Only a human-attested placement child reaches `completed_unverified` (G17). [DOC] 148, 202d |
| G03 plural approval | `support_assembly.py:778-782,839-860,897-900` | G29: `FAILED` `automatic_plural_approval_unavailable` when `correction.review.automatic_plural_approval: refuse` (committed default; plural approval is never minted). Two bounded paths exist: (1) decision 295 F2 — a schema-0.7 `count` region with `automatic_count_removal.enabled` gets a minted approval bound to the VLM-selected k instance ids, mask, union, request and requirement digests, any selection refusal is G29 `automatic_<code>` ([N087](N087-count-surplus-deficit-support.md#surplus-remove-k-of-f2-decision-295-r3-count-remove-code-and-cpu-test)); (2) decision 963 — `correction.review.automatic_plural_approval: allow_all_within_limits` admits bounded `RegionSelection.ALL` on non-host existing regions (`REMOVE`/`REPLACE`) within `correction.support_preview.max_plural_candidates` with `approve_envelope=False`, while counts over the cap refuse G30/G29 (`automatic_sam_review_required` / `automatic_plural_approval_unavailable`), multi-candidate layout-changing `ALL` operations still refuse G36 `automatic_interaction_envelope_not_approved`, and `ONE`/`ROI` (G30) and host-region (G31/G34) rules remain unchanged |
| G04 route authorization | `candidate_coordinator.py:438-454,901-927` | G09: `completed_unverified` with the best candidate, else `FAILED`; grants are minted only through G03 and never extended |
| G05 SAM review | `sam3_adapter.py:492-495`; `support_assembly.py:864-867,972-1018` | G30: proceed only for exactly one trusted candidate per ONE/ROI region; every other SAM result is a pre-candidate `FAILED` with a SAM reason code |
| G06 protected evidence | see correction | G28: `FAILED` unless the deployment declares `automatic_protected_evidence: deployment_attests_no_masks` |
| G07 relation | `support_assembly.py:1053-1137,1296-1334`; `candidate_coordinator.py:716-723,819-849` | G32 (pre-candidate, `FAILED`) and G16 (relation candidate, `completed_unverified`) |
| G08 global edit | see correction | G33 (registry recipe approval proceeds; permission refusal stays hard G34) and G18-G20: automatic pass only with verifier target confirmation, a durable structural pass and `automatic_global_pass: structure_verified`; otherwise `completed_unverified` |
| G09 candidate review | `candidate_coordinator.py:708-757,800-889`; `result_gate.py:120-223` | G22-G25: a not-completed reviewable result advances to the next configured route, everything else exits with the ranked best candidate as `completed_unverified`; `AWAITING_CANDIDATE_REVIEW` is closed for automatic jobs |
| G10 reference authority | see correction | G34: unchanged hard refusals |

## Gates the first version omitted

| Pre-change location [CI] | Trigger | Implemented gate |
|---|---|---|
| `correction_runtime.py:1159` | planner `NEEDS_REVIEW` (`planning_requires_review`) | G01 `FAILED` |
| `correction_runtime.py:1286,1308` | candidate run cancelled or raised | G07 |
| `correction_runtime.py:1418` | cancellation cleanup failed | G06 |
| `correction_runtime.py:1442` | background task failure | G05 |
| `correction_runtime.py:1476`; `correction_jobs.py:2927-2936` | planning ambiguity, restart after ambiguous work | G04, G08 (never retried) |
| `candidate_coordinator.py:413`, `:776` | routes exhausted before and after a gate rejection | G10, G25 |
| `candidate_coordinator.py:728-734`, `:865-872` | ADD final count required | G17 |
| `candidate_coordinator.py:761-766` | verified empty-mask no-op | G24 |
| `candidate_coordinator.py:882`, `:888` | review of a non-production route or a placement child | G26 (unreachable for automatic jobs) |
| `correction_jobs.py:800-833`, `:1040`, `:1088-1121` | placement decision, parent state, completion proof | G02, G17 (substrate unchanged; automatic never records a decision) |
| `support_assembly.py:653,732,740` | stale support evidence, SAM provenance, undefined selection | G30, G34 |
| `support_assembly.py:768,786-830` | host contact, SAM error, timeout, deadline | G30, G31 |
| `support_assembly.py:921-950` | plural interaction envelope | G29, G32 |
| `result_gate.py:128-133,138` | technical evidence unresolved, visual verification missing | G22 (candidate returned unverified) |
| `candidate_coordinator.py` cleanup, probe and unsupported branches | cleanup failed, capability probe raised, last route unsupported | G11-G13, G23 |

## P3 follow-up (NATIVE-ONLY resolution, deadline exits, reference refusals)

| Topic | Behaviour [CI], tests in `test_automatic_native_resolution.py` and `test_automatic_p3_lifecycle.py` |
|---|---|
| Route eligibility (R-025, R-172) | The mint grants only routes the coordinator would run (`_first_eligible_service_id` per index); the cursor path stays bound to the cursor route. An ineligible route is skipped with no grant and no editor call. |
| All routes ineligible | Mint refuses G34 `candidate_route_unsupported` (job `FAILED`, hard-refusal disposition); the coordinator uses G34 when every skip was an eligibility refusal, G25 once a real attempt exists (`completed_unverified`, never review). |
| Deadline (R-205) | New gate G37 (`AutomaticGate.deadline`): a deliverable candidate ends `completed_unverified`, none ends `TIMED_OUT`; a hard refusal (G34) at the deadline stays `FAILED`. Non-automatic modes end `TIMED_OUT` at the deadline (unchanged; `candidate_coordinator.py` loop top, in-run and window exits). The `job_deadline_exceeded` disposition reason is added only when the job deadline has passed, not for a candidate-window exit. |
| Editor-placed ADD (decisions 289a, 291a, 295) | New gate G38 (`UNVERIFIED_ELSE_TERMINAL`): a result whose only gate reason is `editor_placed_preservation_unverifiable` (policy `unverified`, or `visual` without a bound `no_change`) ends `completed_unverified`. G17 does not apply to an editor-placed result in automatic mode (its count is a mandatory visual requirement inside the gate); manual review keeps the hand count. No mask-free route: G34 `editor_placed_route_mask_bound`. Tests: `test_editor_placed_*.py`. |
| Plan-less best-effort edit (R3-ALWAYS-IMAGE B3b-2, decisions 378, 384, 409) | New gate G39 (`HARD_REFUSAL`, `best_effort=True`): a planner, audit, VLM or SAM outage (allowlisted reasons only, automatic job, no reference, semantic preservation, no placement job, `correction.best_effort_edit.enabled`) runs one editor call without a plan on the first production route that fits the request mask, and delivers the raw candidate `completed_unverified` as `unverified` + `mask_free_best_effort` or `user_mask_best_effort`, never `passed`. SDXL with no mask returns the source (`not_edited` + `editor_mask_required`). A request with `allow_pose_change` or `allow_layout_change` false adds a keep-it preservation line to the instruction; both permissions are recorded in the candidate summary and proven against the stored request. Every refusal (E5, E7, E8) keeps the old exit and names `best_effort_*` in the disposition. The store refuses a candidate record that names a best-effort token on any transition except the `best_effort` one. Tests: `test_best_effort_*.py`. |
| Planning-gate region re-plan (R3-ALWAYS-IMAGE B4b, example E6, decisions 375-378, 384, 386; not a human gate) | Not a gate: a masked job whose first plan lies wholly outside the user mask is re-planned inside the planning gate, before the single review bundle is stored, so exactly one plan is ever authorized per route. Up to `correction.region_replan_max_attempts` (committed profiles: 1; 0 turns it off; no source ceiling) hinted edit calls (`QwenAuditService.replan_region`: the mask box in percent, outward rounded, and the targets already tried; text only) run, each followed by a SAM preview of the new plan; only the pixel test (`edit_has_support_in_mask`, shared with the B4a drop) accepts a re-plan, never the reply or the hint. A re-plan must keep every requirement's status and edited-requirement set, use only `existing` regions and reconcile to an authorized EDIT. A crash, a malformed reply, a SAM failure, an unsupported plan or a changed mask counts as a failed attempt. Every attempt is recorded (`RegionReplanEvidence`: index, plan digest, outcome `in_region`/`out_of_region`/`crashed`/`malformed`, SAM mask digests, stage milliseconds) inside the stored bundle, so a changed record changes the bundle digest, and the same bundle serves review mode. All attempts failing keeps the first plan, and execution answers the source (`not_edited`, `user_mask_excludes_plan`). A deadline stops further attempts; a gate crash settles the job ambiguous as any planning crash. Skipped (named limits): the full audit protocol, a gate with the automatic reference stage, and non-`existing` regions. Latency (decision 386) is not measured: every attempt is one planner call plus one SAM run, and the 600 s service timeouts stay a GPU-round input; so does SAM reuse. Tests: `test_region_replan_*.py`. |
| Reference refusals (R-190) | Unsupported reference codes are G34 `FAILED`; `NEEDS_REVIEW` reference codes are G23 `FAILED` with the precise reason kept in the disposition (`extra_reasons`). |
| Scope facts (N-b) | The coordinator reads the global fact from the reviewed plan stored on the authorization, the mint's source; absent facts fail closed at G09 (F2). |
| Reserved namespace (N2) | `is_reserved_reviewer_id` is an allowlist: an identity that is not pure ASCII after NFKC is reserved (stored ids are ASCII-only), and an ASCII identity is compared as a folded skeleton (case, width, control removal) with `automatic-mode` and `auto-`; the lookalike table is defence in depth only. |
| Recovery (N3) | A human-queue (or runnable) `CorrectionJobLimitError` refuses startup and runs no work: only candidate-review rests (G26) and stopped or past-deadline jobs (G36) are settled; plan-review and route-authorization rests stay untouched, logged `automatic_rest_deferred_startup_refused`, and settle at the next startup (PM decision pending user review). |

## Closed questions

1. Plan allowlist: the mint binds job, plan, source and config hashes and only the configured ordered production-eligible routes; the job deadline caps it.
2. Route authorization: minted by the runtime (decision 214, D-A1), never extended beyond what an operator could grant. Pre-candidate gates end `FAILED` with a gate-specific reason (decision 214, D-A2).
3. Plural selection: refused unconditionally at G29 when `correction.review.automatic_plural_approval: refuse` (committed default). Two bounded exceptions apply: schema-0.7 `count` regions with `automatic_count_removal.enabled` (decision 295 F2), and `correction.review.automatic_plural_approval: allow_all_within_limits` (decision 963), which admits non-host `RegionSelection.ALL` (`REMOVE`/`REPLACE`) bounded by `correction.support_preview.max_plural_candidates` with `approve_envelope=False`; `ONE`/`ROI` (exactly one SAM candidate), host-region bounds, and multi-candidate layout-envelope refusals (G36) remain unchanged.
4. Protected-evidence gaps: unattested evidence is a pre-candidate `FAILED` unless the deployment declares the no-mask attestation (open user decision Q1 in the task file).
5. Relation envelopes and candidates: never approved automatically.
6. Structural thresholds for 153b: no calibrated metric set exists, so the default is `completed_unverified_only`.
7. Result schema: `completed_unverified` plus the `AUTOMATIC_DISPOSITION` artifact (reason, ranking inputs, verifier relation, false-pass fields).
8. Retry and ranking: bounded by the configured route chain (order then fallback) and, per route, `max_edit_rounds` same-editor rounds (decision 282c); ranking is mandatory-check count, then fraction, then outside-support drift, then earliest ordinal.

## Validation

Source inspection cannot establish qualification. The false-pass target remains separate: report the one-sided 95% Clopper-Pearson upper bound on the accepted pass population over the 60 selected R3-E2E prompts. Tracked tests: `tests/unit/test_automatic_*.py`.
