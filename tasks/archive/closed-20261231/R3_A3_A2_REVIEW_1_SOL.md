> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿Reviewed `2896e4b..7921bc6` on `r3-a3-20261007`. **Two blocking findings remain in the new retention lifecycle.** Research and Configuration audit tables are present. The focused run passed **655 tests**, including all **12 base-byte goldens**; all three reviewer mutants were killed.

No tracked files were edited and no commit was made.

| Triage | Class-level result and sibling sweep |
|---|---|
| T1 — synthesis | Fixed for mismatch REPLACE/ATTRIBUTE and opted-in ADD. Checked both triggers, independent switches, dependent requirements, permission refusals and plan restoration. |
| T2 — stated facets | Fixed. Checked exact facet echo, stated attributes, verifier-only leaders, additional editor images, omitted judgements and inconsistent absence results. |
| T3 — image naming | Fixed through closed vocabulary admission and system instructions. Swept positional forms, image nouns, unknown words/scripts, compatibility characters and editor-bound text. |
| T4 — negation | Fixed conservatively. Unknown vocabulary refuses even inside trusted spans; excluded, REMOVE and quantity-zero cases remain excluded. |
| T5 — cancellation | Fixed for blocked headers and bodies, socket shutdown and watcher cleanup. Connect/DNS retains its documented timeout bound. |
| T6 — explicit references | Fixed for explicit IDs, inline references and curator bundles; execution refuses mixing. |
| T7 — forged REMOVE binding | Fixed at plan validation and durable reload. |
| T8 — base comparison | Fixed: nine profile digests and three gate payload digests passed their base pins. |
| T9 — raw replies | Fixed for audit, placement and identity, including received failed replies. Stage, job, canonical encoding and content digest are checked. |
| T10 — port/literal classification | Fixed: port zero refuses; error-body bound is classified consistently. |
| T11 — retention | **Partially fixed. F1 and F2 below remain.** |
| W1 — superseded claims | Corrected in the attempt-2 handoff. |

Decision 162b passes: ADD synthesis is false in all ten tracked correction profiles/examples. REPLACE/ATTRIBUTE has a separate flag, and disabling either flag prevents that operation’s synthesis.

**F1 — P1, reproduced: revocation leaves prepared references executable**

**Location:** [correction_jobs_api.py:1025](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3/src/image_correction/correction_jobs_api.py:1025), with the unchecked finalization path at [auto_reference_execution.py:130](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3/src/image_correction/auto_reference_execution.py:130).

**Bug class/root cause:** revocation invalidates stored material but leaves previously prepared authority usable. Preparation copies reference bytes into support evidence and identity attachments. The revocation endpoint purges disk artifacts without invalidating or cancelling the active attempt. Editor dispatch and automatic-reference finalization do not recheck revocation.

**Exact reproduction:** using the existing test helpers:

1. Create `_approved(_support(EditOperationKind.REPLACE), SamExecutor((_mask((1, 1, 5, 6)),)))`.
2. Construct `Stored(fresh_project_local_path, support, verdict="mismatch")`.
3. Call `_prepare(stored, support, _resolved())`.
4. Call `_revoke_owned_auto_references(stored.store, "job-1", job.actor_id, job.etag)`.
5. Assemble the already-prepared support with `assemble_correction_pipeline_input(..., sam_executor=executor, preservation_strategy=NATIVE_ONLY_PRESERVATION)`.
6. Run the real `CorrectionPipeline` with a labelled editor double that records received references and returns `UNSUPPORTED`.
7. Separately finalize the existing `_passed()` fixture with `ScriptedJudge(default="match")`.

**Observed:**

- Purge state became `completed`; a fresh registry reload refused.
- Assembly still returned `ready`.
- The editor double received both revoked reference images **after purge completed**.
- Finalization made an identity call using cached material and returned `passed_automated_checks`.

The editor probe deliberately refused; the finalization probe used labelled passing evidence. Neither result claims live inference.

**Expected:** revocation must prevent subsequent dispatch and identity use, and must prevent a passing result based on revoked references.

**Sibling sweep:** reproduced on planned ADD and REPLACE paths. Both route families retain prepared bytes across support assembly. Record-, policy- and blob-based revocation reach the same purge primitive and have the same missing invalidation. Started/incomplete purges block reload but likewise do not invalidate prepared material.

**Why it matters:** an owner can successfully revoke rights while a pending attempt subsequently uses the revoked images.

**Minimal fix:** invalidate/cancel affected active attempts, check a durable revocation generation at dispatch and final acceptance, and coordinate those checks with revocation so the same race cannot recur. Add a barrier-controlled regression covering revoke between preparation and editor dispatch.

**F2 — P2, reproduced: an absent references block disables expiry cleanup**

**Location:** [correction_jobs_api.py:636](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3/src/image_correction/correction_jobs_api.py:636) and [correction_jobs_api.py:1102](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3/src/image_correction/correction_jobs_api.py:1102).

**Bug class/root cause:** retained-data cleanup depends on whether the current feature configuration exists. An absent `correction.references` block is supported and means off. The runtime maps absence to `None`, which disables periodic retention. Startup recovery sweeps only once.

**Exact reproduction:**

1. Use `composed_runtime(fresh_project_local_path)` and `populate(runtime.store)`.
2. Transition the job through `QUEUED`, `PLANNING`, then `AWAITING_PLAN_REVIEW`.
3. Set the API clock to the bundle’s valid initial time.
4. Start `create_correction_jobs_app(..., auto_reference_retention_interval_seconds=None)` inside its lifespan context.
5. Advance the clock beyond bundle expiry while leaving the service alive and the job paused.
6. Read the automatic image artifact.
7. Repeat with an explicit `0.01` interval as a control.

**Observed:** with `None`, the expired image remained readable and purge state remained `none`. With the explicit interval, retention started and the image read refused.

**Expected:** images retained from an earlier auto configuration must expire even after automatic retrieval is disabled by removing its optional block.

**Sibling sweep:** explicit auto/off blocks supply a cadence; absent/null blocks do not. The direct app factory also permits omission. Startup expiry and terminal transitions work, but they do not cover later expiry of a paused job.

**Why it matters:** decision 161e’s retention deadline can be missed indefinitely on a supported configuration path.

**Minimal fix:** make retention cadence independent of retrieval activation. Alternatively, refuse startup when unpurged automatic images exist without a configured ongoing retention mechanism. Add the absent-block, paused-job expiry regression.

| Review dimension | Coverage and result |
|---|---|
| Correctness | T1–T10 and 162b pass; F1/F2 block 161e. |
| Edge/failure paths | Missing judgements, malformed replies, unavailable retrieval, caps, purge failures and retries checked. |
| Security/secrets | No `.secrets/` access or external provider calls. Revocation authorization lifetime fails in F1. |
| Evidence binding | Candidate manifest verified for 50 files; restoration, reply and material binding checked. |
| Configuration audit | Tables present; profile values and overrides checked. F2 exposes the absent-block lifecycle gap. |
| Lifecycle/cleanup | Terminal purge, expiry, revocation and retry checked; F1/F2 remain. |
| Concurrency | Client ownership and purge pagination checked; prepared-material revocation race reproduced. |
| Platform neutrality | Windows CPU execution and source inspection; Linux execution `not_run`. |
| Tests | 655 passed with Hypothesis `explore`; three reviewer mutants killed. |
| Docs | Handoff and tables reviewed; documentation updates remain deferred to acceptance. |

Tests used the canonical interpreter, required isolation variables, forward-slash worktree `PYTHONPATH`, parent/child import-origin assertions, `-n 2`, and worktree-local basetemp/cache paths. The selected set covered the automatic-reference modules and evidence scopes. Full-suite, GPU, live-model, visual and performance testing were `not_run`.

The named probe, mutant and basetemp trees were removed: **22,843,722 bytes reclaimed**. The main run’s stock `project_tmp` fixture also created paths in shared `.tmp/tests`; their individual ownership was not recorded, so unattributed shared directories were left untouched. That cleanup residual needs PM handling after parallel work finishes.

Git status remains clean at `7921bc6`.

VERDICT: FAIL

Codex session ID: 01a11667-853e-7113-855e-7ff39e662bdc
Resume in Codex: codex resume 01a11667-853e-7113-855e-7ff39e662bdc
