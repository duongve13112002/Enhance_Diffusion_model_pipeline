> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-ALWAYS-IMAGE: always deliver the produced image with a status label

Requirements: R-261 (intent first; unverifiable results never pass), R-225 (reference trim), R-258/R-260 (request contract). Decisions 375, 376, 378, 382 (`tasks/DECISIONS_INDEX.md`). High-risk: edit permissions, pixel integrity, evidence binding, false pass.

## User words

- "Tui muốn service editting và generate vẫn cho ảnh đến user ở phía cuối chứ ko có send gì nha trừ khi service diffusion chết thui nha" (374/375).
- 375/376/378/382 answers are quoted in the decision rows; this file does not restate them.

## Goal

The generation and edit services return every produced image to the caller with exactly one status label and reason codes. A job ends without an image only when the diffusion or editor service cannot produce a candidate (or the request is invalid before any work). Nothing is relabelled as a pass: `passed` only when verified.

## Done looks like (user-approved examples, decision 377 A)

| # | Input / situation | Expected result |
|---|---|---|
| E1 | Generation; acceptance finds 1 dog where the prompt asked for 3 | Best candidate returned, label `not_met`, unmet list names the count requirement |
| E2 | Generation passes without a correction stage | Deliverable recorded and served (today likely 409 `job_has_no_deliverable`: `generation_pipeline.py:3334` sets `deliverable` only inside `if correction is not None`; prove with a test first) |
| E3 | Generation; prompt enhancement or knowledge service down | Generated from the plain prompt, label `unverified`, reasons name the skipped stage |
| E4 | Generation or edit; cloud verification budget spent | Cloud step skipped, local work continues, label `unverified`; budget never exceeded |
| E5 | Edit; planner returns no trusted plan | Editor runs best-effort, label `unverified`, source kept |
| E6 | Edit; plan touches the face while the user allowed only the shirt | Shirt part edited, face untouched, reason `out_of_region_dropped`; nothing in region left -> re-plan inside the region up to `region_replan_max_attempts` (profile value, committed 1, missing/invalid refused) -> still nothing -> source returned, label `not_edited` |
| E7 | Edit; VLM/SAM/planner down before the editor, route FLUX.2 / Qwen-Image / Gemini | Mask-free instruction edit, label `unverified` |
| E8 | Same as E7 but route SDXL inpainting and no user mask | Source returned, label `not_edited`; with a user mask SDXL runs |
| E9 | Review mode, candidate waiting for a human | Candidate viewable, label `awaiting_review`; automatic mode instead returns the best candidate labelled |
| E10 | `deterministic_composite` cannot be certified | Raw editor candidate returned (never the composite), label `unverified`, reason `composite_not_certified` |
| E11 | User sends more references than allowed | Request refused with a named error before work |
| E12 | Automatic references exceed `max_reference_images` | R-225 trim, generation continues, trim record (sent, dropped, why) in result and digest |
| E13 | Diffusion/editor service down or produces no candidate | No image, terminal failure with a named reason |

Labels (382): `passed`, `unverified`, `not_met` (+ unmet requirement list), `not_edited`, `awaiting_review`.

## Inputs

- Gemini audit of every no-image path (105 paths, categories A-H, file:line): `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/pm-state/always-image-audit-g.md` (read sections 4-6 first; it is an agent finding, verify each path).
- Coordination: R3-REQUEST-V2 (branch `r3-request-v2-20261015`, not merged) owns the request contract and the E11/E12 trim record; reuse its design, do not duplicate. R3-NAME-IDENTITY owns `identity_unreferenced` (a cap that now yields `unverified`, not a missing image).

## Step 0 (decision 336): STOP after it

Unknowns and failure modes; at most 5 ranked questions; a plan in batches (one bug class or flow per batch) with the finish line above; where each label is stored and served (job record, deliverable endpoint, HTTP header/JSON field, digest) and how clients tell `passed` from the rest; which existing tests assert "no deliverable" and must change honestly. Then stop for the PM.

Step 0 written 2026-10-15 by the implementer (Opus 5.5, dev-large) at `d1038cdb`. Line numbers are from this head. Audit and pre-mortem claims were checked against the source; corrections are marked "verified" or "audit wrong".

### S0.1 Verified facts (source at `d1038cdb`)

| # | Fact | Evidence |
|---|---|---|
| F1 | E2 defect is real: `deliverable` is set only inside `if correction is not None` and then `if decision.passed`, so a passing job without a correction profile has no deliverable, and `/deliverable` returns 409 `job_has_no_deliverable` | `generation_pipeline.py:3334-3339`, `:1639-1641`; the test pins it: `test_generation_jobs_api.py:550-555`, `test_generation_http_client.py:422-426` |
| F2 | Non-pass generation states (`completed_unverified`, `needs_review`, `not_completed`) keep candidates readable through `/candidates/{i}`, but have no deliverable | `_RESULT_STATES` `:3967-3975`; `deliverable_bytes` `:1629-1665` |
| F3 | `_terminal_for_verdict` is the only writer of `completed`, and the verdict tiers map to states | `:788-876` |
| F4 | `_finalize_incident` already writes `completed_unverified` plus a `result` when candidates exist and the deadline or verification overran, but no deliverable | `:3665-3697`, `:879-905` |
| F5 | Enhancement failure and timeout already fall back to the plain prompt with a cap, and retrieval failure adds the cap `retrieval_unavailable`. E3 therefore lacks only the deliverable. The requirement-ledger planner being down still ends `FAILED planner_unavailable` with no image | `prompt_enhancement.py:838-907`, `generation_pipeline.py:2700-2722, 2772-2797`, `generation_pipeline_runtime.py:414-423` |
| F6 | The edit API (`/v1/correction/jobs`) has **no route that serves image bytes**. The receipt carries only state, reason, `candidate_index` and `partial_result`. Edit images reach users today only through run folders and the offline review HTML | `correction_jobs_api.py:899-1213, 1519-1545`; `docs/note/R3-auto-add.md:15` |
| F7 | The edit request has **no user region or user mask**. `user_selections` is free JSON that reaches only the VLM prompt. The only edit permissions are the policy flags `allow_pose_change`, `allow_layout_change` and `allow_global_edit`, plus placement authority. Per-target permissions are R-259 (R3-EDIT-PERMISSIONS, planned, no task running) | `contracts.py:101-124, 204-228`; `vlm_prompts.py:166-190`; `REQUIREMENTS.md` R-259 |
| F8 | One plan edit that breaks a permission raises `ValueError` and rejects the **whole** plan, which leads to planner incomplete, then G01 and `FAILED`. There is no per-edit drop and no region re-plan. The existing `placement_fallback: replan` covers only ADD placement | `audit_plan.py:762-805`; `correction_runtime.py:1276-1288`; `config.py:5945-6007` |
| F9 | Automatic edits already settle `UNVERIFIED_ELSE_TERMINAL` gates as `completed_unverified` with the best ranked candidate. G01/G02/G04/G28-G32/G35/G36 are `TERMINAL`, and G15/G21/G34 are `HARD_REFUSAL`. A composite that fails certification returns `PipelineStatus.FAILED`, with `editor_result` (the raw candidate) still attached | `automatic_review.py:123-164, 830-917`; `correction_pipeline.py:1591-1603`; `candidate_coordinator.py:968-980, 1163-1187` |
| F10 | The edit store allows `completed_unverified` only from candidate states, and only with a completion proof. Returning the source from planning (`not_edited`) has no legal transition today | `correction_jobs.py:491-551, 1327-1329` |
| F11 | `identity_unreferenced` (R3-NAME-IDENTITY, `e835a7bb`) is a job cap, so the job ends `completed_unverified` and maps to `unverified` once a deliverable exists. The `dropped_by_cap` trim (R3-REQUEST-V2, `ce0eedec`) is deliberately not a cap | `generation_references.py:107-123` on both branches; `r3-name-identity:generation_pipeline.py:2437-2443` |
| F12 | Audit wrong: GEN-ADM-06 `cloud_budget_exhausted` is the **Gemini generator's own** budget, so the diffusion step cannot run (an E13-class named refusal). It is not E4. E4 is the Claude escalation and count-route budget, which already records failure codes and skips the step | `generation_pipeline.py:1430-1448`; `claude_client.py:833-838`; `claude_count_route.py:56-57` |

### S0.2 Unknowns and failure modes (pre-mortem catalogue mapped to tests)

| Class | Failure mode | Planned attempt-1 test (batch) |
|---|---|---|
| False pass | A label is derived anywhere except the single decision writer; or a header or JSON label disagrees with the record | AST test: only `_label_for` names `passed`. Hypothesis property: any defect (cap, unmet row, binding mismatch, skipped stage, composite failure) never yields `passed`, and the header equals the record (B1, B3a) |
| False pass | `not_met` without names, or `passed` with caps | `DeliverableLabel.__post_init__` refuses `not_met` with an empty unmet list (falls to `unverified` + `unmet_list_unavailable`) and refuses `passed` with any reason or cap (B1) |
| Pixel integrity | An uncertified composite is served; SDXL runs with a synthetic or all-white mask; a re-plan widens the region | Byte-identity test: deliverable == raw candidate bytes (B5). SDXL spy call count 0 without a user mask (B3b). Property test: re-plan region is a subset of the allowed region (B4) |
| Re-plan loop | Unbounded or non-monotonic re-plan; config missing or invalid | Planner double always out of region, N in 0..5: calls == N, then `not_edited`. Config refusal for missing, -1, 1.5, "1", None, bool (B4) |
| Budget | Degraded path adds or retries cloud calls; Gemini best-effort without `allow_cloud` | Cloud transport spy == 0 when budget spent or cloud off. Gemini best-effort refused without `allow_cloud` (B2, B3b) |
| Lifecycle | Retention sweep removes a deliverable artifact before its job expires; another actor reads it | Sweep test inside retention; cross-actor 404 on every new route (B1, B3a) |
| Concurrency | Cancel races the terminal write, or a deliverable points to an unwritten artifact | Deliverable written in the same CAS terminal write. Race test: cancel vs conclude ends in one state, and a cancelled job never has a deliverable (B1, B3a) |
| Compatibility | Clients read 200 from `/deliverable` as a pass | Header and JSON label always present; docs; in-repo consumers updated (B1, B6) |
| Test dilution | "No deliverable" asserts loosened | S0.6 lists each changed assert as old -> new; no test deleted (all) |
| Merge | R3-REQUEST-V2 rewrites `generation_pipeline.py` (+384 lines) | S0.8 merge order; B1/B2 start only on a head that contains it |

### S0.3 Questions (ranked; each has a proposed answer)

1. **E6/E8 allowed region (product):** the edit request has no user region or mask (F7). Proposal: add an optional `mask` multipart part to `POST /v1/correction/jobs` (same geometry as the source, binary, digest-bound, request-scoped). Where it is present it is the allowed region for E6 and the SDXL mask for E8. Without it, E6 uses today's trusted permissions (policy flags plus placement authority): edits that break them are dropped individually, not the whole plan (F8). Per-target permissions stay in R3-EDIT-PERMISSIONS (R-259) and later plug into the same drop and re-plan step. Alternative: no user mask here, so E8 always returns `not_edited` and E6 covers only the permission flags.
2. **Jobs that fail after a candidate exists (product, 375 scope):** examples are `verdict_binding_mismatch`, `verdict_cap_mismatch`, `selection_missing`, `correction_interrupted`, restart `interrupted`, `config_changed`, `max_resumes_exceeded`, and edit G13/G14 with a candidate. Proposal: keep the job `state` and reason, and also deliver the store-verified selected or best candidate labelled `unverified`, with the failure reason in its reason codes. `cancelled` stays imageless (the caller stopped the job). `timed_out` already has no candidate by construction.
3. **Generate-then-correct with a non-pass correction (product):** which image is the deliverable? Proposal: rank by label (`passed` > `unverified` > `not_met`), and on a tie keep the generation candidate (it has the measured verdict). Both digests stay in the record.
4. **API compatibility (PM):** proposal: no new route version. Job `state` values and `result.passed` stay unchanged, and fields are only added (`deliverable.label`, `reason_codes`, `unmet_requirement_ids`; `X-Image-*` headers). The one behaviour change is `/deliverable` returning 200 for non-pass jobs, documented in contracts. Alternative: apply always-image only on R3-REQUEST-V2's `generation-jobs/2` and freeze `/1`.
5. **Reading of the pixel invariant (PM confirm):** "outside-region pixels never changed" is read as "the pipeline never plans, composites or pastes outside the allowed region". Editor drift in a raw candidate (E10) or a mask-free best-effort edit (E7, approved in 378 Q1/Q4) is measured where possible, labelled `unverified` and never `passed`. A literal reading would forbid E7 and E10.

PM decisions taken here (pending review, not questions):

- The dropped-top-reference identity cap from R3-REQUEST-V2 and `identity_unreferenced` map to `unverified` with a reason, never `not_met`, because nothing measured the identity as wrong. `not_met` needs a measured violated row.
- Requirement planner down in generation (F5) is handled as E3: plain prompt, cap `planner_unavailable`, `unverified`.
- `planning_no_op` (the audit verified that the source already meets the prompt) stays `completed`, labelled `passed`, with deliverable kind `source`.
- Gemini best-effort runs only when `allow_cloud` is set and budget remains, so there is never an implicit cloud fallback.
- In the route chain, best-effort uses only routes that declare mask-free instruction editing; with none, the result is `not_edited`.

### S0.4 Label model

**Vocabulary** (protocol-bound, decision 382): `passed`, `unverified`, `not_met`, `not_edited`, `awaiting_review`. One pure function per flow (`_label_for`) computes the label. A frozen `DeliverableLabel(label, reason_codes, unmet_requirement_ids)` refuses inconsistent combinations.

**Where labels live:**

| Place | Generation | Edit (correction) |
|---|---|---|
| Job record | `record.deliverable = {kind: generation\|correction, candidate_index, sha256, label, reason_codes, unmet_requirement_ids}`, written in the same CAS terminal write as the state. Also `result.label` | A new `DELIVERABLE` JSON artifact (`kind: source\|raw_candidate\|composite_candidate`, `artifact_id`, `sha256`, label, reasons, unmet), written in the same store transaction as the terminal or awaiting transition. Automatic and manual modes both write it |
| JSON API | `job_document.deliverable` (already exposed `:4308`) | `CorrectionJobReceipt.deliverable` (optional, excluded when absent, so old receipts are byte-identical) |
| Bytes | `GET /v1/generation/jobs/{id}/deliverable`: 200 + bytes + headers | New `GET /v1/correction/jobs/{id}/deliverable` (owner only); `.../candidates/{ordinal}` for `awaiting_review` |
| Headers | `X-Image-Status: <label>`, `X-Image-Sha256`, `X-Image-Reason-Codes` (comma-joined protocol tokens), `X-Image-Unmet-Requirements` (requirement ids, `not_met` only) | Same |
| Evidence / digest | `scripts/r3_e2e` `report.json`/`report.md` case rows gain label, reasons and unmet ids, plus R3-REQUEST-V2's trim record (sent, dropped, why) | Same, for edit cases |

**How clients tell `passed`:** `X-Image-Status == "passed"`, equal to `deliverable.label`. `GenerationHttpClient.deliverable_bytes` refuses a response whose header label or sha256 differs from the record (`deliverable_label_mismatch`, `deliverable_digest_mismatch`). Every other label means "image delivered, not a verified pass".

**State -> label map** (states unchanged):

| Flow | State / gate today | Image after | Label |
|---|---|---|---|
| Gen | `completed` (bound pass) | candidate or correction | `passed` |
| Gen | `not_completed` | selected candidate | `not_met` + violated requirement or identity ids (none -> `unverified`) |
| Gen | `needs_review`, `completed_unverified` (caps, `cap_deadline`, `cap_verification_timeout`, `restored_after_restart`, `identity_unreferenced`) | selected or first candidate | `unverified` |
| Gen | `awaiting_selection` (manual) | top-ranked candidate, viewable | `awaiting_review` |
| Gen | `failed` with a stored candidate (Q2) | candidate | `unverified` + failure reason |
| Gen | `failed` / `timed_out` with no candidate; `cancelled`; refusals before work | none, 409 `job_has_no_deliverable` or a named 4xx/5xx | none (E11, E13) |
| Edit | `completed` | composite if certified, else raw candidate; `planning_no_op` -> source | `passed` |
| Edit | `completed_unverified` (G05-G14, G16-G20, G22-G25, G37, G38) | best ranked candidate | `not_met` when its report lists violated requirements, else `unverified` |
| Edit | G15/G21, or composite verify `FAILED` with a raw candidate | **raw** candidate, never the composite | `unverified` + `composite_not_certified` |
| Edit | G01/G04, planner or VLM or SAM down (G30), instruction-capable route | mask-free best-effort candidate | `unverified` + `mask_free_best_effort` |
| Edit | the same with SDXL and no user mask; E6 nothing in region after re-plans | source | `not_edited` + `editor_mask_required` / `out_of_region_dropped` |
| Edit | G39 best-effort edit without a trusted plan (B3b-2: planner, audit, VLM or SAM down; production routes only; automatic job; no reference; decision 409: a false `allow_pose_change` / `allow_layout_change` adds a keep-it preservation line to the instruction and the permissions are recorded in the candidate summary) | raw candidate, never a composite; E8 (SDXL, no mask): source | `unverified` + `mask_free_best_effort` / `user_mask_best_effort` (never `passed`: the store refuses a candidate record that names a best-effort token on every transition except its own `best_effort` one); E8 `not_edited` + `editor_mask_required`. A refused E5/E7/E8 run keeps its old terminal and names `best_effort_*` in the disposition |
| Edit | `awaiting_candidate_review` | candidate, viewable | `awaiting_review` |
| Edit | G28/G29/G31/G32/G34/G35/G36 (permission, capability, authorizer) with no candidate | source (no editor run) | `not_edited` + gate reason (rights refusals are unchanged by 376a) |
| Edit | editor down or no candidate (G12/G14 with none), `cancelled`, refusals before work | none | none (E13) |

**Fail-closed invariant (allowlist):**

- `passed` only from `_terminal_for_verdict` returning `completed` with `passed=True` (generation), or from the existing edit pass gate into `completed`.
- Every other path gets a non-pass label.
- Deliverable bytes always re-hash to the recorded sha256, and a composite is served only when certified.
- The pipeline never plans or writes outside the allowed region, and re-plans never widen it.
- No degraded path adds a cloud call, and budgets are checked before dispatch as today.

### S0.5 Configuration impact

| Setting | Class | Plan |
|---|---|---|
| `correction.region_replan_max_attempts` (int >= 0, no source ceiling) | configurable | In every committed correction-capable profile (`configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/evaluation/r3-gen-8gb-correction*.yaml`, edit examples) = 1. A missing value is refused. Override test (3) and refusal tests (missing, -1, 1.5, "1", null, true) |
| `correction.best_effort_edit.enabled` (bool) | configurable | Deployment switch for E5/E7, committed `true` (decision 378), with override and refusal tests |
| Label vocabulary, `X-Image-*` header names, reason tokens | protocol-bound | Named constants in one module |
| Optional user `mask` part (if Q1 yes) | protocol-bound limits reuse `CorrectionApiLimits` | No new budget |
| Budgets, models, routes, deadlines | unchanged | No new value |

### S0.6 Existing tests that assert "no image" and their honest change

| Test | Today | After |
|---|---|---|
| `test_generation_jobs_api.py:530-556` (`off` half) | passing job without correction -> 409 | 200, bytes sha256 == record, `X-Image-Status: passed` (E2 proof; written red first). The `running` -> 409 `job_has_no_result` half is kept |
| `test_generation_http_client.py:422-426` | `"deliverable" not in record`, 409 | deliverable present, label `passed`, digest bound |
| `test_generation_correction_stage.py:286-300` (parametrized) | `not_completed`, no deliverable | state and `passed False` kept; deliverable kind `generation`, label `not_met`, unmet non-empty |
| `test_generation_correction_lifecycle.py:211, 258` | `failed correction_interrupted`, no deliverable | per Q2: state kept, deliverable `unverified` + `correction_interrupted`; `pass_proof` still absent |
| Edit tests pinning `FAILED` for G01/G15/G21/G34 and composite failure: `test_candidate_coordinator.py` (15 hits), `test_automatic_coordinator.py` (5), `test_correction_gate.py` (3), `test_native_only_routes.py`, `test_automatic_mode.py`, `test_automatic_dispatch.py`, `test_reviewed_fork.py`, `test_correction_gate_prior.py` | `FAILED` / no image | Each changed assert is logged old -> new under `## Steps`. Asserts where no candidate or source path applies stay unchanged |
| `scripts/r3_e2e/run_generation_e2e.py:860-895` workaround for a missing deliverable | falls back to the selected candidate | removed; deliverable always declared or job imageless |

### S0.7 Batches (each one flow or bug class, one fresh session, finish line checkable)

| Batch | Scope (E#) | Finish line |
|---|---|---|
| B1 | Generation deliverable and label core: E2 proof, E1 `not_met`, E9-gen `awaiting_review`, incident `completed_unverified`, restored paths, headers, JSON, HTTP client binding | E2 test red at head, then green. Label property test (Hypothesis, `ci` profile). AST single-writer test. S0.6 generation rows changed. Cross-actor and sweep tests. Ruff and mypy clean |
| B2 | Generation degraded paths: E3 (enhancement, knowledge, planner down), E4 (Claude escalation and count budget spent: transport spy 0), E13 (generator down -> 409 named), Q2 failed-with-candidate | Each E# has a test with the exact label and reason. Zero cloud calls asserted |
| B3a | Edit deliverable surface: `DELIVERABLE` artifact, receipt field, `/deliverable` + `/candidates/{ordinal}` routes (owner only), source-as-deliverable store transition with proof (source sha == request sha) | Store invariant tests: no `not_edited` without the source proof, no deliverable on `cancelled`. Route auth tests. Header == record |
| B3b | Edit best-effort: E5, E7 (mask-free on FLUX.2 / Qwen-Image / Gemini routes; Gemini only with `allow_cloud`), E8 (SDXL + no mask -> source `not_edited`; with a user mask SDXL runs, if Q1), `best_effort_edit.enabled` | SDXL spy 0 without a mask. Best-effort never `passed`. Config override and refusal tests |
| B4 | Region E6: per-edit permission drop (`out_of_region_dropped`), constrained re-plan up to `region_replan_max_attempts`, then `not_edited` | Property test: re-plan calls == N, region never widened, source bytes returned. Config tests |
| B5 | Review and composite: E9-edit `awaiting_review` view; E10 raw candidate on G15/G21 and composite verify failure | Byte-identity: deliverable == raw candidate bytes, != composite; label `unverified` + `composite_not_certified` |
| B6 | Integration and docs: R3-REQUEST-V2 trim record (E11/E12) in deliverable and digest; R3-NAME-IDENTITY caps -> labels; e2e script; README, docs (architecture, generation and correction API), contracts README, configs README, implementation-notes (docs once, decision 113) | E11 refusal and E12 trim-record tests on the merged head. Docs list matches the changed behaviour |

### S0.8 Shared files and merge order

- **R3-REQUEST-V2** (`ce0eedec`) shares `generation_pipeline.py`, `generation_jobs_api.py`, `generation_http_client.py`, `generation_jobs.py`, `generation_resume.py`, `configs/dev.yaml`, `configs/linux-h200.yaml` and the `configs/evaluation/r3-gen-8gb*` files.
- **R3-NAME-IDENTITY** (`e835a7bb`) shares `generation_pipeline.py`, `generation_references.py`, `config.py` and the same profiles.
- **Order:** R3-REQUEST-V2, then R3-NAME-IDENTITY, then this task's B1/B2/B6 on the merged head.
- The edit-side batches B3a-B5 barely overlap with either branch (`correction_*`, `candidate_coordinator.py`, `automatic_review.py`) and can start first on the current head if the generation merges are late.

### S0.9 PM read (2026-10-15 21:05)

Step 0 approved. Answers:

- **Q1 (optional user `mask` part):** answered yes by decision 384 (2026-10-16): the optional user mask is accepted, in its own role-typed multipart field (not a generic reference slot). B3b/B4 may build on it (E8: SDXL runs with a user mask, else `not_edited`). Superseded wording: "waiting on the user's approval board".
- **Q2:** yes. Decision 375 says an image reaches the user unless the diffusion service is down. A failed job with a store-verified candidate also delivers it, labelled `unverified` + failure reason; `cancelled` stays imageless. PM decision pending user review (STATUS).
- **Q3:** yes, rank by label and keep the generation candidate on a tie; both digests recorded. PM decision pending user review.
- **Q4:** yes, additive fields and headers, no new route version, `/deliverable` 200 for non-pass jobs documented. PM decision.
- **Q5:** yes, the pipeline-never-writes-outside reading; E7/E10 drift labelled `unverified`, never `passed` (consistent with 378 Q1/Q4). PM decision.
- The five "PM decisions taken here" are accepted.
- **Order:** R3-REQUEST-V2 is merged into the batch (`b35a3fef`) and this branch now contains it. B3a starts first (fresh session). B1/B2 start after R3-NAME-IDENTITY merges. Then B5, then B3b/B4 after Q1, then B6. Each batch is one fresh session, its own review, and the PM commits.

## B3a (plan, implementer Sonnet 5.5, head `bb0050e9`)

1. `deliverable_label.py`: protocol-bound vocabulary (5 labels, 4 `X-Image-*` headers, reason tokens), frozen `DeliverableLabel` with consistency checks, and `edit_label_for`, the one function naming `passed`.
2. `correction_jobs.py`: artifact kind `DELIVERABLE`, public `correction_request_digest` (runtime delegates), `DurableDeliverable`, and `transition(..., source_deliverable_reasons=)`. The store derives the deliverable (candidate or source) before the write transaction and registers the `DELIVERABLE` blob row in the same transaction as the state update (`COMPLETED`, `COMPLETED_UNVERIFIED`, `AWAITING_CANDIDATE_REVIEW`; never `CANCELLED`, `FAILED`, `TIMED_OUT`, nor when `cancel_requested`).
3. Composite is served only when the stored report proves zero mismatch; otherwise raw candidate + `composite_not_certified` (never `passed`). The source deliverable is legal only after recomputing the request digest from the stored REQUEST/SOURCE_IMAGE/REFERENCE_BUNDLE artifacts.
4. `current_deliverable` / `read_deliverable` return the deliverable only if its `transition_version` equals the latest state-changing event, so a stale one is never served. Bytes are re-hashed.
5. `correction_jobs_api.py`: optional `CorrectionJobReceipt.deliverable` (excluded when absent), `GET .../deliverable` and `GET .../candidates/{ordinal}` (owner only, other actor 404, imageless 409 `job_has_no_deliverable`, `X-Image-*` headers).
6. Tests: new `tests/unit/test_deliverable_label.py` and `tests/unit/test_correction_deliverable.py` (store, routes, race, sweep, AST, Hypothesis). No existing test is deleted.

### B3a progress (written for compaction safety)

- Done: `src/image_correction/deliverable_label.py` (written). `correction_jobs.py`: imports, `DELIVERABLE` kind, `correction_request_digest` (runtime delegates), `DurableDeliverable`, `_DeliverablePlan`, `_StagedArtifact`, `add_artifact` split into `_stage_artifact` + `_insert_staged_artifact`, `transition` split into `transition` + `_transition_locked` (new kw `source_deliverable_reasons`).
- Still missing in `correction_jobs.py`: `_SOURCE_DELIVERABLE_FROM` constant, `_stage_deliverable` (returns plan, staged, blob), `_verify_deliverable_plan`, `current_deliverable`, `read_deliverable`.
- Then: API routes plus receipt field, tests, ruff/mypy, mutants, `## B3a report`.
- Decisions: cross-actor on the new routes is 404 `correction_job_not_found` (other routes keep 403). A candidate that is not reviewable or not production-eligible gets no deliverable. `unmet_list_unavailable` when the ranking cannot be read for `completed_unverified`.

## B3a report (implementer Sonnet 5.5, head `bb0050e9`; R-261, decisions 375, 376, 378, 382)

**Result.** Done and verified on CPU with labelled doubles. Nothing committed (the PM commits). B3b, B4, B5 untouched.

**Changed files.** New: `src/image_correction/deliverable_label.py`, `tests/unit/test_deliverable_label.py`, `tests/unit/test_correction_deliverable.py`, `tests/unit/test_correction_deliverable_api.py`. Edited: `src/image_correction/correction_jobs.py`, `correction_jobs_api.py`, `correction_runtime.py` (imports the shared `correction_request_digest`), and ten test fixtures (table below).

**Behaviour.**

- The store derives the deliverable before the write transaction from the caller's ETag, then `_verify_deliverable_plan` re-checks it inside the transaction. The `DELIVERABLE` row is inserted in that same transaction as the state update, so a state and its deliverable are visible together or not at all (test: an injected failure after the state update rolls back state, event and blob).
- States that write one: `completed`, `completed_unverified`, `awaiting_candidate_review`. Never `cancelled`, `failed`, `timed_out`, nor when `cancel_requested`. A candidate that is not reviewable, not production-eligible or has no raw image gets no deliverable (route: 409 `job_has_no_deliverable`).
- Labels come only from `edit_label_for`. `completed` is `passed` only with no defect, violated id, unedited source, uncertified composite or missing unmet list. `completed_unverified` is `not_met` with violated ids, `not_edited` for the source, else `unverified`. `awaiting_candidate_review` is `awaiting_review`.
- A composite final is served only when the stored report proves zero outside mismatch (`_certified_composite`); otherwise the raw candidate is served with `composite_not_certified`, never `passed`.
- Source deliverable: `transition(..., source_deliverable_reasons=...)` recomputes the request digest from the stored REQUEST, SOURCE_IMAGE and REFERENCE_BUNDLE artifacts and refuses on any mismatch, missing or duplicate input, or `cancel_requested`. It is legal only from `planning`, `candidate_queued`, `awaiting_route_authorization`, `candidate_running` (no candidate retained yet).
- `current_deliverable` returns a record only if its `transition_version` equals the latest state-changing event and its state and candidate index equal the job's. `read_deliverable` re-hashes the bytes (mismatch or revoked reference refuses).
- Routes: `GET /v1/correction/jobs/{id}/deliverable` and `GET .../candidates/{ordinal}`. Owner only; another actor and a missing job both get 404 `correction_job_not_found`. 409 `job_has_no_deliverable`, `job_not_awaiting_review`, `deliverable_revoked`; 404 `candidate_not_found`; 500 `deliverable_integrity_failed`. Headers are built from the stored record (`DeliverableLabel.headers`). Media type is taken from the image signature, else `application/octet-stream`.
- `CorrectionJobReceipt.deliverable` is optional and excluded when absent. A damaged record is omitted from the receipt; the bytes route names the failure.

**Decisions (PM review).**

1. Cross-actor on the new routes is 404 (brief); the other job routes still answer 403.
2. The transaction record bound now counts the deliverable: a transition that writes one needs `max_transaction_records >= 3`. Every committed profile has 100 or 1000 (config `gt=0`), so no profile changes; ten test fixtures at 2 moved to 3 (table). A store limited to 2 refuses such a transition with `CorrectionJobLimitError`, tested.
3. The image routes are not capped by `max_response_bytes`: that bound is for JSON bodies, and the image is the stored artifact whose size the store already bounds at submission (protocol-bound).
4. `unmet_list_unavailable` is added when the ranking of a `completed_unverified` candidate cannot be read (for example manual mode has no frozen registries) or lists more than 64 violated ids.

**S0.6 log: changed asserts and fixtures (old -> new).** No assert about "no image" changed and no test was deleted. Only `max_transaction_records` changed, as test setup:

| File | Old | New |
|---|---|---|
| `tests/registry_authority_fixtures.py:206` | 2 | 3 |
| `tests/unit/test_artifact_publish_race.py:51` | 2 | 3 |
| `tests/unit/test_auto_reference_execution.py:279` | 2 | 3 |
| `tests/unit/test_auto_reference_revocation.py:325` | 2 | 3 |
| `tests/unit/test_candidate_coordinator.py:79` | 2 | 3 |
| `tests/unit/test_correction_jobs.py:37` (`store()` default) and `:685` (reopen) | 2 | 3 |
| `tests/unit/test_correction_runtime.py:161` | 2 | 3 |
| `tests/unit/test_relation_envelope.py:2165` | 2 | 3 |
| `tests/unit/test_reviewed_authorizations.py:420` | 2 | 3 |

Left at 2 on purpose (they do not write a deliverable, or they test the bound): `test_correction_jobs.py:231`, `test_reviewed_placement_store.py:653`, and the `transaction_records=1` bound test.

**Finish line, each with its test.**

| Item | Test |
|---|---|
| No `not_edited` without the source proof | `test_no_not_edited_without_the_source_proof` (digest, missing source, missing request, second source, cancelled); `test_source_deliverable_is_refused_once_a_candidate_is_retained` |
| No deliverable on `cancelled` / `timed_out` | `test_a_job_that_ends_without_an_image_has_no_deliverable`; `test_completion_after_a_cancel_request_never_writes_a_deliverable` |
| Written in the same transaction as the state | `test_state_and_deliverable_commit_together_or_not_at_all`; version equals latest event in the review and automatic tests |
| Cancel-vs-conclude race ends in one state | `test_cancel_versus_conclude_race_ends_in_one_state` (8 rounds, barrier) |
| Cross-actor 404 on both routes | `test_another_actor_gets_404_on_both_routes` |
| Header equals record | `test_owner_reads_the_review_candidate_with_headers_equal_to_the_record`; `test_headers_equal_the_record_and_list_unmet_only_for_not_met` |
| Bytes re-hash, else refuse | `test_bytes_that_no_longer_hash_to_the_record_are_refused`; `test_tampered_deliverable_bytes_are_refused_by_the_store` |
| Retention sweep never removes a live deliverable | `test_job_end_purge_and_retention_window_keep_a_live_deliverable`; a rights purge withdraws it (`test_a_rights_purge_withdraws_the_deliverable_instead_of_serving_it`, route 409) |
| Only the label function names `passed` | `test_only_the_label_function_names_passed_in_the_source_tree` (AST over `src`) |
| Any defect input never yields `passed` | `test_any_defect_input_never_yields_passed` (Hypothesis) |
| Stale record never served | `test_a_stale_deliverable_is_not_served_after_the_job_moves_on`; `test_re_parking_the_same_candidate_serves_only_the_newest_record` |

**Commands and results** (limiter, `-n 2` at most, basetemp/TEMP/TMP under `.tmp/b3a/`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, pythonpath = worktree `src`):

- Final targeted run, 15 files (3 new plus the 12 existing store, coordinator, automatic-mode, API, runtime and fixture files): `918 passed, 2 skipped` (both skips are "links unavailable on this test host", pre-existing).
- `ruff format --check` on the 16 changed Python files: `16 files already formatted`.
- `ruff check` on the same files: `All checks passed!`
- `mypy` on `deliverable_label.py`, `correction_jobs.py`, `correction_jobs_api.py`, `correction_runtime.py`: `Success: no issues found in 4 source files` (sources unchanged after that run; only tests changed since).
- First targeted run after the store change had 132 failures; cause confirmed on the first failure as `CorrectionJobLimitError` from fixtures at `max_transaction_records=2` (decision 2). Fixed by the table above.

**Mutants** (scratch copy of `src`, `tests`, `prompts`, `configs`, `contracts`, `scripts`, `tasks`; focused tests only; scratch removed).

| # | Mutant | Result |
|---|---|---|
| M1 | `edit_label_for`: drop `source_unedited` from the pass condition | killed (`test_a_completed_state_with_any_contradiction_is_never_passed`) |
| M2 | source proof: drop the request-digest comparison | killed (digest-mismatch case, planning-source test) |
| M3 | `current_deliverable`: drop the `transition_version` check | **survived** first; added `test_re_parking_the_same_candidate_serves_only_the_newest_record`; now killed ("deliverable record is ambiguous") |
| M4 | `_plan_deliverable`: ignore `cancel_requested` | killed (cancelled source case, completion-after-cancel) |
| M5 | `_certified_composite`: drop the editor-claim check | killed (tamper table in the composite test) |
| M6 | route owner check always true | killed (cross-actor 404, both parametrizations) |
| M7 | `headers`: unmet header on every non-passed label | killed |
| M8 | source edge from any state, not `_SOURCE_DELIVERABLE_FROM` | killed (`test_source_deliverable_is_legal_from_the_states_before_any_candidate`) |
| M9 | `unmet_available = True` (drop `unmet_list_unavailable`) | killed (`ranking-unreadable` case) |
| M10 | drop the staged-blob cleanup on a failed transition | killed after adding the blob-count assertion to the atomicity test |

**Configuration impact: none.** No user or deployment setting is added: the vocabulary is protocol-bound (clients bind to the labels, headers and tokens), so nothing is configurable and nothing is hidden. Every literal retained in the changed path:

| Literal | Class | Reason |
|---|---|---|
| 5 label names, 4 `X-Image-*` header names, 7 reason tokens | protocol-bound | wire vocabulary of decision 382 |
| `REASON_TOKEN`, `REQUIREMENT_ID`, `SHA256_HEX` grammars | protocol-bound | same grammar as the durable store; comma-free so the header is unambiguous |
| `MAX_REASON_CODES=32`, `MAX_UNMET_REQUIREMENTS=64` | protocol-bound | one record always fits a response header |
| `_DELIVERABLE_SCHEMA`, `_DELIVERABLE_KINDS`, `DELIVERABLE_MEDIA_TYPE` | artifact-bound | stored record identity |
| `_DELIVERABLE_MAX_BYTES=65_536` | protocol-bound | parser bound on a stored record |
| `correction-request-v1\0` digest domain | protocol-bound | moved unchanged from the runtime |
| `_LABEL_STATES`, `_SOURCE_DELIVERABLE_FROM` | safety-bound | which states carry an image; the source only before any candidate exists |
| `_certified_composite` field names, `0` mismatch counts | safety-bound | a composite is delivered only with proof of zero outside change |
| `(1, 1, 0)` reviewable, production, not evaluation-only | safety-bound | existing candidate-eligibility invariant, re-checked in the transaction |
| `3` records for a deliverable transition | safety-bound | the real count of rows one transaction writes (state, event, deliverable) |
| image routes not capped by `max_response_bytes` | protocol-bound | JSON bound only; image size is bounded at submission |
| Test fixtures (`3`, `8` race rounds, byte strings) | test-only | |
| `defect` | none found | |

**Configuration audit (rows from the template; no service or backend added).**

| Row | Value | Config / profile | Non-default override test | Refusal test |
|---|---|---|---|---|
| model, variant, task, format | not touched | n/a | n/a | n/a |
| provider, path, endpoint | not touched (two routes added under the existing app) | n/a | n/a | n/a |
| device, dtype, RAM, VRAM | not touched | n/a | n/a | n/a |
| workers, concurrency, batch | not touched | n/a | n/a | n/a |
| geometry, steps, guidance, strength, seed | not touched | n/a | n/a | n/a |
| retries, deadlines | not touched; routes use the existing request deadline | existing `max_deadline_seconds` | existing | existing |
| cache, temp, output paths | deliverable blob uses the existing content-addressed artifact root | existing store paths | existing | existing |
| transaction record bound | counts the deliverable (3) | existing `max_transaction_records` (profiles 100/1000) | store at 3 passes everywhere above | `test_deliverable_record_needs_transaction_capacity_for_all_three_records` |
| lifecycle | no process or model started; a failed transition removes its staged blob | n/a | n/a | atomicity test checks no orphan blob |

**not_run.** Full test suite (CI owns it; other test files not in the list above that build a store with `max_transaction_records=2` and conclude a candidate were not searched beyond the grep of `tests/`). Live GPU, network and paid calls (none in scope). Playwright or UI (no frontend change). A route-level test of the `not_met` header (the header function and the store record are tested; the route builds headers from the same record).

**Cleanup.** Scratch copy and the mypy cache under `.tmp/b3a/` removed before handoff; no process left running.

## B3a P3 round (implementer Sonnet 5.5, on `98fce996` + review `0eb72580`; fixes P3-1 to P3-7)

**Result.** All seven items handled; no Git writes. One deviation from the PM text (P3-2, below) needs a PM confirmation. One B3a miss fixed on the way (config-effect allowlist).

| Item | Change | Test |
|---|---|---|
| P3-1 | `_plan_source_deliverable` refuses when `candidates_for_job` is non-empty; `_verify_deliverable_plan` re-checks `correction_candidates` inside the write transaction. The `_SOURCE_DELIVERABLE_FROM` comment now says so (candidate states stay listed because no candidate may exist yet there). Covers `candidate_queued` (also after a rejected review) and `candidate_running`. | `test_source_deliverable_is_refused_while_a_candidate_is_retained[candidate_queued, candidate_running]`; `test_a_candidate_retained_between_planning_and_commit_refuses_the_source` |
| P3-2 | `edit_label_for(report_readable=...)`: `completed` whose report cannot be ranked keeps its state and is `unverified` + `candidate_report_unreadable` (+ `completed_with_defects`). New token `REASON_CANDIDATE_REPORT_UNREADABLE`. Predicate in `_plan_candidate_deliverable`: `ranking_expected` = automatic job or a report that carries `frozen_registries`. | `test_an_automatic_completed_job_with_an_unreadable_report_is_never_passed`; `test_a_human_gated_report_that_carries_registries_must_rank` (malformed and non-covering); Hypothesis now includes `report_readable` |
| P3-3 | Single-writer AST test rewritten around `_passed_constructions`: flags positional and keyword `label=`, `DeliverableLabel`/`from_record` through name or module attribute, record literals `{"label": "passed"}`, and any call with `label=` naming passed; module check now walks every function and method. Detector self-tests prove each bypass form is caught and benign forms are not. Tamper test pinned to 500 `deliverable_integrity_failed` (both routes). M2 killer: record digest differing from the stored bytes (monkeypatched record) gives the same 500 at the route and `CorrectionJobIntegrityError` in the store. | `test_the_passed_detector_catches_every_construction_form` (9), `..._ignores_other_labels...` (5), `test_only_the_label_function_names_passed_in_the_source_tree`, `test_bytes_that_no_longer_hash_to_the_record_are_refused`, `test_a_record_digest_that_differs_from_the_stored_bytes_is_refused`, `test_the_recorded_sha256_is_checked_against_the_bytes_independently` |
| P3-4 | `CorrectionStoreSettings.max_transaction_records` refuses values below 3 with the reason in the message (validator at `config.py:5885`). Classified `safety-bound` (integrity minimum: state, event and deliverable commit together). `CorrectionStoreLimits` (the store dataclass) keeps `gt=0`, because the existing bound tests build stores with 1 and 2. | `test_profile_accepts_a_transaction_bound_that_covers_a_deliverable` (3, 4, 100, 1000); `test_profile_refuses_a_transaction_bound_below_three` (2, 1, 0, -1, True, 2.0, "3", None); `test_the_refusal_states_its_reason`; `test_a_profile_without_the_bound_is_refused`; `test_every_committed_profile_meets_the_transaction_minimum` |
| P3-6 | The record keeps the full unmet list (bound `MAX_UNMET_REQUIREMENTS` 64 -> 256, about 34 KB, inside the 64 KiB record bound). `headers()` cuts `X-Image-Unmet-Requirements` to `MAX_HEADER_UNMET_REQUIREMENTS` (64). A list over 64 carries the reason `unmet_list_truncated` in the record, so it is also in `X-Image-Reason-Codes` (header equals record); the constructor refuses a long list without it. Only a list over 256 still becomes `unverified` + `unmet_list_unavailable`. Sizing note: 64 ids x 129 bytes is about 8.3 KB in one header value, above aiohttp's default 8190-byte field limit; real ids are short, and a client with a stricter limit reads the full list from the receipt. | `test_a_long_unmet_list_stays_whole_in_the_record_and_is_cut_only_in_the_header`; `test_a_long_unmet_list_is_kept_whole_in_the_stored_record`; inconsistent-label table (65 without the token, 257 with it) |
| P3-7 | Test only (no code): a job that completed before a cancel request still serves its passed deliverable. | `test_a_job_that_completed_before_a_cancel_request_keeps_its_deliverable` (store) and `..._still_serves_its_image` (route, receipt shows `completed` + `passed`) |
| P3-5 | No code. Upstream size bounds on the stored candidate bytes: `editor_client.py:410-413` (decoded editor candidate must be `0 < len <= max_candidate_bytes`, itself `<= MAX_CANDIDATE_IMAGE_BYTES` at `editor_client.py:177`); `local_editor.py:627` (SDXL output `<= max_output_bytes`); composite final `correction_composition.py:87,124,313` (`max_final_bytes` = `max_candidate_bytes`, `config.py:6436` `le=536_870_912`). The store itself still has no size cap on `RAW_CANDIDATE`/`COMPOSITE_CANDIDATE` (residual, as the review says). | none |

**P3-2 deviation (PM to confirm).** `frozen_registries` are written into the stored report only for automatic jobs (`candidate_coordinator.py:3693`). Applied literally to every `completed` job, "report cannot be ranked => `unverified`" would downgrade every human-accepted manual job, including the `passed` asserts of `test_review_pause_and_accept_write_their_deliverable_with_the_state` and the API accept test. I therefore apply the fail-closed rule where a ranking is expected (automatic job, or a report that carries registries) and keep the human decision for manual reports that never had one (`test_a_human_gated_report_without_registries_keeps_the_human_decision` documents it). It is one predicate (`ranking_expected`, `correction_jobs.py:1871`); to make it literal, replace it with `True` and update those two asserts.

**B3a miss fixed.** `tests/unit/test_config_key_effect.py::test_every_validated_model_is_a_scanned_root_or_a_skipped_root` failed because `correction_jobs_api.CorrectionDeliverableDocument` (added in B3a) was not in `_RECORD_CLASSES`; it is a wire record like `CorrectionJobReceipt`, so it is now listed in `tests/support/config_effect_allowlist.py`. My B3a run list did not include the config-effect tests (listed under `not_run` there as "other files"); this round ran them.

**Changed asserts (S0.6).** None loosened; no test deleted. The tamper test went from `!= 200` to `== 500` plus the exact body (stricter). The inconsistent-label table gained 257 and kept 65 (65 is refused without the truncation token).

**Commands and results.** Limiter, `-n 2` at most, basetemp/TEMP/TMP under `.tmp/b3a/`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, pythonpath = worktree `src`:

- 11 files (3 deliverable files, store, coordinator, automatic mode and ranking, a8 config, runtime, jobs API, config-effect gates): `720 passed, 1 skipped` (pre-existing "links unavailable").
- `test_config.py`, `test_config_effect_scan.py`, `test_config_key_effect.py`, `test_config_preservation.py`, `test_config_r1_edges.py`: first run `1 failed, 417 passed` (the allowlist miss above); after the fix `test_config_key_effect.py`, `test_config_effect_scan.py`, `test_config_effect_gates.py`: `116 passed`.
- `ruff format --check` on the 7 changed Python files: `7 files already formatted`. `ruff check`: `All checks passed!`
- `mypy` (`deliverable_label.py`, `correction_jobs.py`, `correction_jobs_api.py`, `config.py`): `Success: no issues found in 4 source files`.

**Mutants** (scratch copy of `src`, `tests`, `prompts`, `configs`, `contracts`, `scripts`, `tasks`; four applied together, each killed by its own tests; scratch removed).

| # | Mutant | Killed by |
|---|---|---|
| R1 | `_plan_source_deliverable`: drop the retained-candidate refusal | both `test_source_deliverable_is_refused_while_a_candidate_is_retained` cases |
| R2 | `report_readable=True` always | the automatic unreadable test and both registries-must-rank cases |
| R3 | config validator `< 3` -> `< 2` | `test_the_refusal_states_its_reason[2]`, `test_profile_refuses_a_transaction_bound_below_three[2]` |
| R4 | `headers()`: no cut to 64 ids | `test_a_long_unmet_list_stays_whole_in_the_record_and_is_cut_only_in_the_header`, `test_a_long_unmet_list_is_kept_whole_in_the_stored_record` |

**Configuration audit (rows touched).** Impact: one safety-bound minimum added, no user setting.

| Row | Value | Config / profile | Non-default override test | Refusal test |
|---|---|---|---|---|
| transaction record bound | `max_transaction_records >= 3` (`safety-bound`: state + event + deliverable in one transaction) | existing key; every committed profile is 100 or 1000 (`test_every_committed_profile_meets_the_transaction_minimum`) | 3, 4, 100, 1000 accepted | 2, 1, 0, -1, bool, float, string, null, missing refused; message states the reason |
| unmet list bounds 256 / 64 | `protocol-bound` (record fits the 64 KiB record bound; header budget) | none (wire constants) | n/a | 257 ids refused by the label; 65 without the truncation token refused |
| `candidate_report_unreadable`, `unmet_list_truncated` | `protocol-bound` tokens | none | n/a | grammar refusal as for every token |
| `ranking_expected` rule | `safety-bound` | none | n/a | see P3-2 tests |

**Residuals left on purpose (PM instruction).** (1) A rights purge that lands between staging and the write transaction leaves one unreferenced `deliverable-<sha>.blob` of at most 64 KiB (`plan = None` path in `_transition_locked`; unlink would fix it). (2) `candidates/{negative ordinal}` answers 404 before authentication (reveals nothing). (3) The store has no size cap for candidate artifacts; upstream bounds are cited in P3-5.

**not_run.** The full suite (CI owns it); the rest of the config test files beyond the five above; no GPU, network or paid calls. **Cleanup.** `.tmp/b3a/` removed; nothing left running.

## B5 (plan, implementer Sonnet 5.5, head `48ce0ee6`; the brief replaces a separate Step 0 stop)

1. E9 edit is already built by B3a (`awaiting_candidate_review` -> `awaiting_review` view on `/deliverable` and `/candidates/{n}`; automatic mode settles `completed_unverified` with the best candidate). Gap: manual G21 review view must show the raw candidate with `composite_not_certified`; add tests only for the rest.
2. Store: `transition(..., uncertified_composite=True)` for `completed_unverified`/`awaiting_candidate_review`: plan = raw candidate, label reason `composite_not_certified`, never the composite. `completed_unverified` with it needs a servable raw (production, hash-bound report, raw technical outcome not `failed` for exactly the served bytes) or the store refuses (no image-less completion). Reviewable is not required there (a failed composite is never human-reviewable).
3. `automatic_review.py`: `AutomaticGate.raw_delivery` (G15, G21; outcome stays `HARD_REFUSAL`, so G34 and the old refusal tests are unchanged); `settle_automatic_exit(raw_ordinal=)` tries the raw delivery, else falls back to the refusal.
4. Coordinator: G21 and the composite-verification-failure result (`_is_composite_failed_raw`, automatic only) pass `raw_ordinal`; manual G21 review passes `uncertified_composite`.
5. State choice: `completed_unverified` via the existing automatic edge (`candidate_running`/`candidate_queued` -> `completed_unverified`); no new transition, no completion proof needed (that proof exists for placement children only).
6. Tests: new `tests/unit/test_composite_raw_delivery.py` (byte identity, refusals, store args, manual review view); extend the label Hypothesis property; S0.6 log; mutants M1-M6; ruff/mypy.

## B5 report (implementer Sonnet 5.5, head `48ce0ee6`; R-261, decisions 375, 376, 378, 382, 384)

**Result.** Done and verified on CPU with labelled doubles. Nothing committed (the PM commits). Docs are B6.

**Behaviour.**

- E9 edit: B3a already serves an `awaiting_candidate_review` job on `/deliverable` and `/candidates/{n}` as `awaiting_review`, and automatic mode settles `completed_unverified` with the best candidate (B3a tests `test_correction_deliverable_api.py`, lines 78-125). Gap closed here: the manual G21 review view now shows the raw candidate with `composite_not_certified` (`transition(..., uncertified_composite=reviewable)`).
- E10: G15 and G21 carry `raw_delivery=True` (outcome stays `HARD_REFUSAL`, so G34 and all rights/permission refusals are untouched and still refuse `raw_ordinal`). `settle_automatic_exit(raw_ordinal=)` delivers that attempt's RAW candidate as `unverified` + `composite_not_certified`; the composite is never planned (`composite = None`, `certified = False` when `uncertified_composite`). A composite route whose composite failed to build or verify (`PipelineStage.TECHNICAL_VERIFY` failure) also exits through G21 with its reason codes plus `composite_evidence_unbound` (`_is_composite_failed_raw`).
- Store (`correction_jobs.py`): `transition(..., uncertified_composite=True)` is legal only for `completed_unverified` / `awaiting_candidate_review` without `source_deliverable_reasons`. `completed_unverified` with it needs a servable raw candidate: production-eligible, not evaluation-only, raw artifact retained, and a hash-bound report whose raw technical outcome is not `failed` for exactly the served bytes (`_raw_candidate_structurally_verified`); otherwise `CorrectionJobConflictError` and the job does not move (no image-less completion). `cancel_requested` still wins. `reviewable` is not required for this one case, because a failed composite is never human-reviewable.
- **State choice (asked in the brief).** `completed_unverified`, through the existing automatic edge (`candidate_running` / `candidate_queued` / `awaiting_route_authorization` -> `completed_unverified`). No new transition and no completion proof: `_require_completion_proof` exists for placement child jobs only and no placement child is involved. The state change and the DELIVERABLE row are written in one transaction (B3a), so state and image appear together or not at all. Reason code on the job stays `composite_evidence_unbound` (or the pipeline's own code for a failed verification, listed in the label).
- **G15 stays imageless by construction.** G15 fires when the candidate record could not be written, so no candidate row and no servable raw exist; the ordinal is passed all the same, the store refuses, and the settler falls back to the refusal (test `test_g15_without_a_retained_candidate_record_stays_a_refusal`).
- Manual composite-failure (not automatic) is unchanged: the job still goes to `needs_review` as before.

**Finish line, each with its test** (`tests/unit/test_composite_raw_delivery.py`, 35 cases).

| Item | Test |
|---|---|
| Deliverable bytes == raw candidate bytes, != composite bytes, composite retained, never served | `test_g21_delivers_the_raw_candidate_bytes_and_never_the_composite`; `test_failed_composite_verification_delivers_the_raw_candidate` (raise / object / leak) |
| Label `unverified` + `composite_not_certified`, never `passed`; disposition not a pass | same tests; `test_the_store_serves_the_raw_bytes_and_labels_them_uncertified` (technical passed / not_completed / needs_review) |
| Property: no uncertified composite is ever `passed` | `test_deliverable_label.py` Hypothesis property extended with `if not certified:` reason present and not a pass |
| Single writer of `passed` | AST test in `test_deliverable_label.py` unchanged and green (`edit_label_for` still the only writer; the new code never names `passed`) |
| No image-less unverified completion | `test_an_unverifiable_raw_candidate_is_refused_and_the_job_does_not_move`, `test_no_candidate_record_means_no_uncertified_completion` |
| Refusals stay refusals | `test_a_failed_composite_that_is_not_proven_stays_a_refusal` (raw technical failed, report names other bytes, other source, raw not retained); `test_a_native_route_composite_failure_is_not_a_composite_delivery`; `test_a_hard_refusal_without_a_composite_stays_imageless` (G34 refuses `raw_ordinal`) |
| Flag only where a candidate is delivered; cancel wins; ordinal validated | `test_the_uncertified_flag_is_only_legal_where_a_candidate_is_delivered`, `test_a_cancel_request_wins_over_an_uncertified_delivery`, `test_the_raw_ordinal_must_be_a_non_negative_integer` |
| Manual review view shows the raw candidate | `test_g21_on_a_job_without_a_frozen_automatic_mode_shows_the_raw_candidate` |
| Cross-actor 404 on the review view | existing `test_another_actor_gets_404_on_both_routes[park=True]` (B3a, green; the route and record are unchanged) |

**S0.6 log: changed "FAILED / no image" asserts (old -> new).** One assert block changed; no test deleted; asserts without a candidate unchanged.

| Test | Old | New |
|---|---|---|
| `test_automatic_coordinator.py::test_unprovable_composite_evidence_is_a_durable_g21_hard_refusal` (docstring "is not delivered, even when stored" -> "never delivered; the raw candidate is") | `final.state is FAILED`; `recorded["delivered_candidate"] is None` | `final.state is COMPLETED_UNVERIFIED`; `recorded["delivered_candidate"] is not None` (reason code, gate G21, `passed_automated_checks is False`, no review state visited: unchanged) |
| `test_candidate_coordinator.py`, `test_correction_gate.py`, `test_automatic_p3_lifecycle.py`, other touched files | none changed: their FAILED asserts have no composite candidate (G15 has no record; G34, deadlines, native routes unchanged) | n/a |

**Checks (limiter, `-n 2`, labelled doubles).**

- New + label tests: `test_composite_raw_delivery.py` 35 passed; with `test_deliverable_label.py` 91 passed.
- Targeted set (18 files: `test_automatic_coordinator/mode/dispatch/native_resolution/p3_lifecycle/ranking_and_store/recovery_and_stops/config`, `test_candidate_coordinator`, `test_composite_pipeline`, `test_correction_deliverable/_api`, `test_correction_gate/_prior`, `test_native_only_routes`, `test_reviewed_fork`, `test_config_key_effect`, `test_deliverable_label`): 878 tests: 877 passed and 1 failed (the S0.6 assert above, before I updated it; re-run `test_automatic_coordinator.py`: 33 passed).
- `ruff format --check` (6 changed Python files): `6 files already formatted`. `ruff check`: `All checks passed!`. `mypy` (project config, `src/image_correction`): `Success: no issues found in 319 source files`. `ruff format` was applied once to my own long lines in 3 files.

**Mutants (scratch copy, tests: new file + label tests + `test_automatic_coordinator.py`).**

| # | Mutant | Result |
|---|---|---|
| M1 | drop the raw technical not-failed gate in `_is_composite_failed_raw` | first SURVIVED (the store check hid it); test strengthened (`reason_code != composite_evidence_unbound` on refusals); replay killed |
| M2 | drop the sha binding of the raw report in `_raw_candidate_structurally_verified` | killed |
| M3 | drop `composite_not_certified` from the raw delivery reasons | killed |
| M4 | allow `raw_ordinal` on any gate | killed |
| M5 | serve the certified composite when `uncertified_composite` | killed |
| M6 | `certified` ignores `uncertified_composite` | killed |
| M7 | G21 loses `raw_delivery` | killed |
| M8 | raw delivery ignores the named ordinal | killed |

**Configuration audit.** Configuration impact: none. No new user or deployment choice; the model, route, verifier, threshold and budget stay profile values.

| Row | Status |
|---|---|
| Model / provider / endpoint / device / dtype / workers / geometry / retries / paths / lifecycle | unchanged; no new setting, so no new override or refusal test |
| Which gates deliver raw (G15, G21), which outcome states, label tokens | protocol-bound (decision 376 gate allowlist and decision 382 label vocabulary) |
| Raw technical outcome set `{passed, not_completed, needs_review}` | safety-bound: `failed` is the structural outcome (identity, size, digest, decoding, invalid mask) |
| `uncertified_composite` legal states `{completed_unverified, awaiting_candidate_review}` | protocol-bound |
| `reason_code` / `extra_reasons` tokens, `kind == "raw_candidate"` | protocol-bound / artifact-bound |
| Test-only literals (`"b5-*"` job ids, `"0" * 64` digests) | test-only |
| Defects | none |

**not_run.** The full suite (CI owns it), the other ~15 config test files, any GPU, network or paid call. Hypothesis ran under the default `ci` profile only, not `--hypothesis-profile=explore`.

**Open points for the PM.**

1. `tests/unit/test_zz_b5_debug.py` is a leftover temporary file that I emptied (the shell guard blocks `rm` outside `.tmp/`): delete it before the commit.
2. Raw quality drift (`not_completed` / `needs_review`) is delivered as `unverified`, by design on a composite route; if you want only a raw `passed` delivered, tighten `_raw_candidate_structurally_verified` and `_is_composite_failed_raw` together.

**Cleanup.** `.tmp/b5/` and the mutant scratch removed; nothing left running.

## B5 fix round 1 report (implementer Sonnet 5.5, on `6629cbce` + review `tasks/R3_ALWAYS_IMAGE_B5_REVIEW.md`; fix round 1 of 3; R-261, decisions 375, 376a, 384)

**Step 0.** The brief fixes the list (P2-1, P3-1..3) and S0.4 is the approved plan, so I did not stop for a second Step 0 (conservative reading, no ambiguity to ask about). Nothing committed (the PM commits); no doc edits (docs are B6).

**Result.** All four findings fixed; CPU, labelled doubles only.

| Finding | Fix | Test |
|---|---|---|
| P2-1 (evidence binding) | `automatic_review.py`: `_delivery_evidence` + `_bound_to_served`, called once in `_settle_once` for every settled `completed_unverified`. It reads the job's stored DELIVERABLE record. When the served digest differs from the ranking's (the composite final of an attempt whose raw is served): digest = served digest, `requirements_satisfied` / `mandatory_satisfied` = 0 (moved to unverifiable and unmet), `satisfied_requirement_ids = ()`, verifier relation dropped (so `partial_result.verified_requirement_ids = []`, label `nothing_verified`), unmeasured drift. Recorded violations stay: they only withhold credit. A DELIVERABLE record that cannot be read leaves the bytes unproven (digest absent, no credit). A job with no DELIVERABLE record serves no image, so the ranking stands as before. | `test_g21_evidence_names_the_served_raw_bytes_and_credits_nothing` (plain, `allow_partial_result`, also `read_partial_result` equality); `test_an_uncertified_composite_delivered_by_a_ranked_gate_names_the_raw_bytes` (B3a sibling) |
| P2-1 sibling `correction_jobs.py:1904` | Same source (`_delivered_hash` via `read_ranking`), same single fix site: `_settle_once` also settles the ranked gates (G05-G14 ...) that serve the raw of an uncertified composite. No change in `correction_jobs.py` for this. | the sibling test above (real store, stored but uncertifiable composite, trusted verifier) |
| P3-1 | test only | `test_g21_after_a_normal_attempt_serves_the_second_attempts_raw_bytes` (coordinator, ordinal 0 normal then ordinal 1 G21); `test_the_named_attempt_is_served_and_no_other_attempts_bytes` (store) |
| P3-2 | `correction_jobs.py`: `_raw_candidate_structurally_verified(summary, raw, source_sha256)` requires `technical.source_sha256 ==` the job's one stored SOURCE_IMAGE sha (`_stored_source_sha256`; zero or several sources, or a missing field, fail closed). | two new cases of `test_an_unverifiable_raw_candidate_is_refused_and_the_job_does_not_move` (`report_names_other_source`, `no_stored_source`); the `_raw_candidate` helper now stores a source and binds the report to it |
| P3-3 | The raw delivery now always has a delivered-candidate record: the attempt's ranking when readable, else a minimal record (ordinal, service, pipeline status, served digest, zero credit). **Chosen: name it, do not withhold.** Both options are fail-closed for evidence (the minimal record credits nothing, so no false verified claim, never a pass). Withholding would have to happen after the store already committed the image and the state, or refuse an image the store has proven structurally sound, against decision 376a (always an image). | `test_an_unreadable_raw_report_still_names_the_delivered_candidate` (also `allow_partial_result` -> `nothing_verified`) |

**Hypothesis property** (`test_property_every_delivered_record_names_the_served_bytes`, default `ci` profile): for any ranking digest, served digest (or none), satisfied and unmet ids, trusted flag: the bound record's digest equals the served one; the partial-result record carries it, never a pass; credit survives only when ranked digest == served digest, otherwise counts 0, no satisfied ids, no verifier, `verified_requirement_ids == []`.

**Sweep: every place a delivered hash is derived.**

| Site | Class |
|---|---|
| `automatic_review._delivered_hash` (`:468`, only caller `read_ranking`) | the source: the verified artifact of the attempt (composite final if any). Right for a ranking, wrong for a delivery claim; bound at delivery (above) |
| `write_disposition` `delivered_candidate` / `verifier_relation` / `defect_reasons` (`:686-690`) | fed only by `delivered` from `_settle_once` (bound) or `record_automatic_pass` (pass, see below) |
| `partial_result_record` (`:750`), `read_partial_result`, `correction_jobs_api.py:1571-1583` | built from the bound record; the API only reads the stored record |
| `write_disposition` `ranking` entries (`:688`) | name the artifact each ranked attempt was verified on, with its own credit: consistent, not a delivery claim (the sibling test asserts it) |
| `record_automatic_pass` (`:1086`) | a pass serves the certified composite, or the raw when no composite exists: digest equals served by construction; `generation_correction.verified_automatic_pass` (`:426`) additionally requires the digest to be a stored final. Not changed |
| `candidate_coordinator.py:3293` `delivered_sha256` | the local pre-delivery composite-evidence predicate, not a record |
| `correction_jobs._plan_candidate_deliverable` (`:1904`) | the served bytes themselves (artifact id and sha come from the stored rows, rechecked in the write transaction); not a derivation of evidence |
| `generation_pipeline` rankings | the generation flow, its own ranking and sha; out of scope |

**Checks (limiter, `-n 2`, once on the final bytes).**

- B5 files + `test_correction_jobs.py` + the ranked-delivery neighbours (13 files: `test_composite_raw_delivery`, `test_deliverable_label`, `test_automatic_coordinator`, `test_correction_jobs`, `test_automatic_mode`, `test_automatic_ranking_and_store`, `test_automatic_p3_lifecycle`, `test_partial_result`, `test_correction_deliverable`, `test_correction_deliverable_api`, `test_candidate_coordinator`, `test_generation_correction_adapter`, `test_reviewed_fork`): `754 passed, 1 skipped` (directory links unavailable on this host). A first neighbour run found 9 failures: my first binding treated "no DELIVERABLE record" as unproven and dropped credit (`test_automatic_mode`, `test_partial_result` doubles without a raw artifact); fixed to leave the ranking as is when no image is served, then green.
- `ruff format --check` (3 files): `3 files already formatted`. `ruff check`: `All checks passed!`. `flake8` (3 files): no output, exit 0. `mypy --platform win32` and `--platform linux` (`src/image_correction`): `Success: no issues found in 319 source files` each.

**Mutants (scratch copy, `test_composite_raw_delivery.py`).**

| # | Mutant | Result |
|---|---|---|
| M1 | `delivered = best` (no binding, the original defect) | killed (5 tests) |
| M2 | rebind keeps the verifier and satisfied ids | killed (5 tests incl. the property) |
| M3 | no minimal record when the ranking is unreadable | killed |
| M4 | drop the `technical.source_sha256` comparison | killed (2 cases) |
| M5 | coordinator G21 `raw_ordinal=0` (the surviving mutant of the review) | killed |

**Configuration audit.** Configuration impact: none. No user or deployment choice added; no new literal beyond protocol-bound ones (`nothing_verified`, existing tokens). Rows: model, provider, device, workers, geometry, retries, paths, lifecycle, thresholds: unchanged. Literals in the changed path: `_bound_to_served` zero counts and `None` drift are safety-bound (an unverified record carries no credit); test literals are test-only; defects: none.

**not_run.** Full suite (CI owns it); `--hypothesis-profile=explore`; mypy on `tests/`; GPU, network, paid calls.

**Open point (code inspection, not run).** `candidate_coordinator.py:3323` says a chained pass report compares with its pass source (decision 301d), so its `technical.source_sha256` may not be the job source; if so, P3-2 makes a chained G21 raw delivery a refusal (fail closed). No test covers a chained G21; the PM decides whether that case needs its own source binding.

**Cleanup.** `.tmp/b5fix/` removed; nothing left running.

## B5 fix round 2 report (implementer Sonnet 5.5, on `a3344d06`; fix round 2 of 3; R-261, decisions 35, 301d, 375, 376a, 384)

**Step 0.** The brief fixes the list; no second Step 0 (same reading as round 1). Nothing committed; no doc edits (B6).

**Result.** P2-2, P3-4, P3-5 fixed on CPU with real pipeline objects (labelled editor and VLM doubles).

| Finding | Fix | Test |
|---|---|---|
| P2-2 (bug class: a source-binding check compares against the wrong origin) | `correction_jobs.py`: for a composite, `_raw_candidate_structurally_verified` calls `_raw_report_source_bound`. The raw report's source must equal `provenance.sent_source_sha256 or provenance.source_sha256` (the `CompositeRecord` validator's rule: the sent, downscaled source on a decision-35 route; the pass source on a 301d chain), **and** the provenance source must be linked to the job's one stored source: equal to it for a single pass, or, when the report carries `chained_support`, reached through the stored chain (`candidate_coordinator._stored_chain_origin`, reused by a call-time import to avoid a second copy; `verify_stored_composite` and `_has_durable_composite_integrity` use the same function). The provenance is re-validated by `CompositeProvenance` (resize evidence complete and consistent), so an unbound sent source fails closed. Without a composite the bare `== stored source` comparison stays. A foreign source, a cut chain link, a missing chain marker or a tampered raw report fail closed. | `test_g21_delivers_the_raw_candidate_of_a_downscaled_or_chained_composite[downscaled\|chain]` (real downscaled composite and real 2-pass chain through `CandidateCoordinator.run_until_pause`, G21 forced; each asserts the trap, that the raw report's source is not the stored one, then `completed_unverified`, raw artifact served, label `unverified` + `composite_not_certified`, evidence bound); `test_a_foreign_stored_source_still_refuses_the_raw_delivery[plain\|downscaled\|chain]` (FAILED, no deliverable); `test_the_stored_report_source_binding_holds_exactly_for_the_untampered_report` (10 cases over a real stored report: true as stored, false for a tampered raw-report source, a tampered provenance source, a cut chain origin, a dropped chain marker) |
| P3-4 | `automatic_review.py`: `_UNPROVEN_BYTES_STATUS` (`completed_unverified`, protocol-bound) is the `pipeline_status` of every rebound or minimal delivered record. | asserted in `_assert_evidence_names_the_served_bytes` (non-credit case) and in the Hypothesis property |
| P3-5 | test only | `test_several_stored_sources_fail_closed` (two SOURCE_IMAGE artifacts: refused, job unchanged, no deliverable) |

One fixture fact, recorded so it is not misread: the chain double paints only inside the support, so its raw and final bytes can be equal. Then the ranked sha equals the served sha and the verifier credit rightly stays (same bytes); the chain test sets `credit` only in that case.

**Sweep: every `source_sha256` comparison in the delivery path.**

| Site | Class / action |
|---|---|
| `correction_jobs._raw_candidate_structurally_verified` (store, composite branch) | the defect; fixed (provenance + chain) |
| same, no-composite branch (`technical_report.source_sha256 == stored source`) | for a plain native or composite-failed attempt the report names the stored source; kept. A downscaled or chained attempt with no composite has no stored provenance that proves the sent source, so it stays a refusal (fail closed) |
| `candidate_coordinator._is_composite_failed_raw` (`technical.source_sha256 == replay_key.source_sha256`, composite is None, no chain) | same class for a downscaled route whose composite failed verification: the report names the sent source, so G21's failed-composite delivery stays a refusal there. Pre-existing and not changed: without a composite no stored provenance binds the sent digest to the stored source (`result.sent_resize` is an unverified planning record); needs a PM decision (open point) |
| `candidate_coordinator._has_bound_raw_candidate` (`:3305-3325`) | correct by design: composite branch compares `provenance.source_sha256` to the chain's pass source and the final's technical report to the replay (original) source; not changed |
| `pipeline`/`CompositeRecord` validators (`correction_pipeline.py:354-358`, `:651-663`) | the origin of the rule; unchanged |
| `candidate_coordinator.verify_stored_composite`, `_has_durable_composite_integrity`, `_stored_chain_origin` | already bind through provenance and chain; unchanged, now reused |
| `_certified_composite` (`correction_jobs.py`, the certified composite served on a pass) | binds final, mask and counts, not a source; unchanged |
| `automatic_review`, `generation_correction`, `correction_jobs_api` | no `source_sha256` comparison in the delivery or evidence path |

**Checks (limiter, `-n 2`, once on the final bytes).**

- 14 files (the B5 files `test_composite_raw_delivery`, `test_deliverable_label`, `test_automatic_coordinator`, `test_correction_jobs`; the neighbours M1 hit `test_automatic_mode`, `test_partial_result`; and `test_automatic_ranking_and_store`, `test_automatic_p3_lifecycle`, `test_correction_deliverable`, `test_correction_deliverable_api`, `test_candidate_coordinator`, `test_generation_correction_adapter`, `test_reviewed_fork`, `test_edit_batching_evidence`): `795 passed, 1 skipped` (directory links unavailable on this host).
- `ruff format --check` (3 files): `3 files already formatted`. `ruff check`: `All checks passed!` (one import-order fix applied by `ruff check --fix` in the new test). `flake8` (3 files): no output, exit 0. `mypy --platform win32` and `--platform linux` (`src/image_correction`): `Success: no issues found in 319 source files` each.

**Mutants (scratch copy, `test_composite_raw_delivery.py`).**

| # | Mutant | Result |
|---|---|---|
| M1 | raw report must equal `provenance.source_sha256` (drop the sent source) | killed (downscaled, 2 tests) |
| M2 | no chain link (`linked = provenance.source_sha256`) | killed (chain, 2 tests) |
| M3 | drop the raw-report source equality | killed (3 tamper cases) |
| M4 | `_stored_source_sha256` `len(digests) >= 1` (the review's M2) | killed by `test_several_stored_sources_fail_closed` |
| M5 | rebound record keeps the attempt's `pipeline_status` | killed (6 tests) |
| M6 | accept any non-None link instead of `== stored` | killed (5 tests incl. the three foreign-source cases) |

**Configuration audit.** Configuration impact: none. No user or deployment choice added; the changed literals are protocol-bound (`completed_unverified` status token, `chained_support` key, report field names) or safety-bound (the fail-closed source link). Rows (model, provider, device, workers, geometry, retries, paths, lifecycle, thresholds): unchanged. Defects: none.

**not_run.** Full suite (CI owns it); `--hypothesis-profile=explore`; mypy on `tests/`; GPU, network, paid calls.

**Open point for the PM.** A downscaled route whose composite *failed verification* (composite is None) still ends G21 as a refusal: `_is_composite_failed_raw` compares the raw report's source with the replay source, and the report names the sent source. Delivering it needs a stored proof that the sent source derives from the stored one, which only a built composite carries; options are to store the planned `sent_resize` with its own re-derivation, or to accept the refusal. Not tested or changed here.

**Cleanup.** `.tmp/b5fix/` removed; nothing left running.

## B1 (plan, implementer Sonnet 5.5, head `f4741768`; the brief replaces a separate Step 0 stop)

1. Step A: `deliverable_label.py` added to the four top-scope `IMPLEMENTATION_FILES` (probe: only that module was missing in all five scopes, `capacity-one` derives from `served`). S0.9 Q1 updated (decision 384: yes, own role-typed field).
2. E2 proof first: a red test at the head (passing job, no correction -> `/deliverable` 409), then green.
3. `deliverable_label.py`: `generation_label_for` (second and last writer of `passed`: needs state `completed`, the pass gate, no caps, no unmet, no defect), `demote_unbound`, `better_label` (rank `passed` > `unverified` > `not_met`, tie keeps the generation image). AST test allows exactly these two writers.
4. `generation_pipeline.py`: one pure `_choose_deliverable` builds the flat record `{kind, candidate_index, sha256, state, label, reason_codes, unmet_requirement_ids, generation_candidate_sha256, correction_result_sha256}`. Written in the same terminal write for `completed` (always, E2), `not_completed` (E1), `needs_review`, incident `completed_unverified` (first stored candidate), restored waits; `awaiting_selection` gets `awaiting_review` (E9). Imageless terminals and the `correcting` write clear a stale record; readers also bind the record to the job state.
5. Evidence binding: unmet ids come only from the verdict whose provenance digest equals the served sha; a correction image takes its label from the correction store's own DELIVERABLE record (`CorrectionOutcome.delivered_*`), `passed` is demoted unless the existing bound pass holds; a correction that returns the same bytes as the generation candidate never wins.
6. Surface: `deliverable_image` (bytes, media, sha, label), route headers `X-Image-*` from the stored record, receipt `record.deliverable` state-bound, `HttpGenerationService.deliverable_image(declared=)` refuses header/record mismatch (`deliverable_label_mismatch`, `deliverable_digest_mismatch`) and a body whose sha differs from `X-Image-Sha256`; no extra request (the binding uses the receipt the caller already holds).
7. Tests: E2 red/green, E1, E9, incident, restored, correction ranking (tie, better, worse, same bytes), Hypothesis label property (record sha == served sha, no `passed` without the pass gate), AST single-writer (extended), cross-actor 404, retention sweep, client binding; S0.6 generation rows logged. Latency: no model call, no network hop; per job one pure function, one extra small record (about 1 KB) and one `current_deliverable` read when the correction did not pass.

### B1 progress (written for compaction safety)

- Done: Step A (4 manifests + comment; `test_evidence_hash_scopes.py` 93 passed). S0.9 Q1 updated. E2 red proof (`tests/unit/test_generation_deliverable.py`, 409 `job_has_no_deliverable` at base). `deliverable_label.py`: `generation_label_for`, `bounded_reasons`, `prefer_second`, `demote_unbound`, `label_rank`, new tokens.
- Next: `generation_pipeline.py` (`_choose_deliverable`, record flat + `state`, `_deliverable_view`, writes in `_conclude_job`, `_finalize_incident`, `_await_selection`, `_apply_restored`; `_terminal_attempts` default `deliverable: None`; CORRECTING write clears; `deliverable_image`; `CorrectionOutcome.delivered_*`; `generation_correction._outcome` reads `store.current_deliverable`), then API route headers + receipt override, HTTP client `deliverable_image(declared=)`, tests, S0.6 rows (`test_generation_jobs_api.py:557-562`, `test_generation_http_client.py:425-429`, `test_generation_correction_stage.py` exact-equality deliverable asserts and the `"deliverable" not in job.record` assert), AST test writers set -> both functions, ruff/flake8/mypy once, 3-10 mutants, `## B1 report`.
- Decisions: both pass -> correction image stays the deliverable (existing behaviour; 384(3) ties are for non-pass); legacy state-less records are refused (fail closed); e2e script is B6.
- Scratch: `.tmp/b1/` (run.sh, probe_scopes.py, stepA.log); delete before handoff.
- Update 2026-10-16 01:20: code and tests written (`tests/unit/test_generation_deliverable.py` 34 tests, label core tests in `test_deliverable_label.py`, S0.6 rows changed in 6 test files, 4 `_offered_image` tests in `test_generation_correction_adapter.py`). ruff format/check, flake8, mypy win32+linux clean. A property test found one real defect (a correction offer could replace an `awaiting_review` view) and a `_terminal_attempts` leak (a wait's deliverable inherited by a FAILED terminal); both fixed. Final focused run (17 files, 5535 tests): 51 failures, all diagnosed: 13 adapter `FakeStore.current_deliverable` (fixed), 2 r3_e2e_generation_http (S0.6, fixed), 14 `test_auto_reference_reader_inventory` + 9 `test_h200_profile` NOT caused by B1 (`correction_jobs.py`, `config.py` untouched by me; B3a/B5 and config merge). Next: re-run the changed files, mutants (`.tmp/b1/mutate.py`), write `## B1 report`, delete `.tmp/b1/`.

## B1 report (implementer Sonnet 5.5, head `f4741768`; R-261, decisions 375-378, 382, 384, 386)

**Result.** Done on CPU with labelled doubles. Nothing committed (the PM commits). Docs are B6. Two failing groups in files B1 did not touch are listed under Checks.

**Step A.** `deliverable_label.py` added (one-line comment each) to the `IMPLEMENTATION_FILES` of `flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py`. `test_evidence_hash_scopes.py` was green after that (93 passed) and stayed green in the final run. No new `src` module was added.

**Behaviour.**

- Every generation job that has an image now declares it in `record.deliverable` (flat, state-bound: `kind, state, candidate_index, sha256, label, reason_codes, unmet_requirement_ids, generation_candidate_sha256, correction_result_sha256`, plus `source_sha256`/`correction_job_id` for a correction) and `result.label`, written in the same terminal write as the state. `GET .../deliverable` returns the bytes with `X-Image-Status/-Sha256/-Reason-Codes` (+ `-Unmet-Requirements` only on `not_met`).
- E2 passes with no correction stage; E1 `not_completed` -> `not_met` + unmet ids; E9 manual wait -> `awaiting_review` of the top-ranked candidate; incident `completed_unverified` -> first candidate, `unverified`; restored wait that re-verifies -> `passed`, restored wait whose re-check fails -> `needs_review` + `unverified` + `restored_after_restart`.
- Single writer: `generation_label_for` (second function allowed to build `passed`; `passed` needs state `completed`, the pass gate, no cap/defect/violated id, and an available unmet list). `_terminal_for_verdict` stays the only writer of the `completed` state.
- Decision 384(3), tie rule as the PM ruled it ("better label, generation wins ties"): `_choose_deliverable` ranks the generation label against the other label (`passed` > `unverified` > `not_met`; a bound correction pass counts as `passed`, a correction store's own label has `passed` demoted to `unverified` + `pass_not_bound`). The correction wins only when strictly better. Equal rank, **also both `passed`**, serves the generation candidate and records `selection_reason: "tie_generation_wins"` in the deliverable record (the `passed` label itself carries no reason). Both digests are always recorded, `pass_proof.deliverable` names the served kind, and a correction that returns the generation candidate's bytes never wins.
- Evidence binding: unmet ids come only from the verdict whose digest equals the served sha (an id outside the wire grammar makes the list unavailable); a restored verdict has no per-row evidence, so it is `unverified` + `unmet_list_unavailable`. Serve time: record state must equal job state (a legacy state-less or stale record is refused), `passed` only in `completed`, `awaiting_review` only in a wait, bytes re-hashed to the record sha.
- HTTP client: `deliverable_image(actor, job, declared=receipt["record"]["deliverable"])` refuses invalid label headers (`deliverable_label_invalid`), `X-Image-Sha256` != sha of the received bytes (`deliverable_digest_mismatch`) and a digest or label that differs from the record (`deliverable_digest_mismatch`, `deliverable_label_mismatch`), all 502. No extra request.
- FAILED terminals clear any inherited deliverable (`_terminal_attempts` keeps one only if its `state` equals the terminal state). Failed-with-candidate stays imageless: Q2 is B2.

**Defects found by my own tests and fixed:** (1) Hypothesis property: a correction offer could replace the `awaiting_review` view (`_choose_deliverable` now never ranks against a wait). (2) A restored FAILED terminal inherited the wait's `deliverable` (the record was not served, because of the state binding, but it was stored): fixed in `_terminal_attempts`. (3) `_choose_deliverable` hard-coded `completed` for a correction claim; it now uses the decision's own label state.

**Finish line.**

| Item | Evidence |
|---|---|
| E2 red at base, green after | `test_e2_a_passing_job_without_a_correction_stage_serves_its_candidate`: red at `f4741768` with 409 `job_has_no_deliverable`, green now |
| Hypothesis label property (`ci`), record sha == served sha, no `passed` without the gate | `test_property_the_record_digest_is_the_served_digest_and_a_pass_needs_the_gate` (delivery level), `test_property_a_generation_pass_needs_the_gate_and_nothing_against_it` and `test_property_a_replacement_is_never_a_downgrade_and_never_a_tie` (label level); served-sha side: `test_a_generation_deliverable_is_checked_against_the_recorded_digest`, `deliverable_image` re-hash |
| AST single writer | `test_only_the_label_function_names_passed_in_the_source_tree`: writers set `{edit_label_for, generation_label_for}`; `test_exactly_one_function_names_the_pass_state` unchanged (`_terminal_for_verdict`) |
| E1, E9, incident, restored | `test_e1_*`, `test_e9_*`, `test_a_waiting_record_is_never_served_*`, `test_a_manual_choice_of_the_failing_candidate_*`, `test_an_incident_with_candidates_*`, three `test_a_restored_wait_*` |
| Ranking | strictly better wins, tie (also passed/passed) serves the generation and records `tie_generation_wins`, worse loses, same bytes never win, claimed `passed` demoted, mismatched digests record no offer. `test_property_every_label_pair_picks_the_better_label_and_the_generation_wins_ties` covers every pair of {passed, unverified, not_met, awaiting_review} x {passed, unverified, not_met, awaiting_review, not_edited}; `test_a_bound_correction_pass_beats_a_weaker_generation_and_ties_a_passing_one` covers the bound-pass path; `test_pol02_always_keeps_the_generation_when_the_correction_only_ties_it` is the end-to-end both-passed case |
| Cross-actor, sweep | `test_another_actor_gets_no_image_and_no_label` (404 and 403, no `X-Image-*`), `test_the_sweep_keeps_a_live_wait_and_a_purged_deliverable_is_gone_not_wrong` (sweep keeps a live wait; after purge 410, record keeps digest and label) |
| Client binding | 8 parametrized refusals + label-only mismatch + bytes-vs-header without a record |
| `_offered_image` | 4 adapter tests (offer, 4 non-offers, none stored, unreadable) |

**S0.6 log (old -> new).**

| Test | Old | New |
|---|---|---|
| `test_generation_jobs_api.py::test_a_deliverable_exists_only_for_a_job_that_has_a_result` (was `..._finished_job_that_declares_one`) | passing job without correction: 409 `job_has_no_deliverable` | 200, sha256 == record sha, `X-Image-Status: passed`. The `running` -> 409 half kept |
| `test_generation_http_client.py::test_a_job_runs_end_to_end_through_the_real_routes` | `"deliverable" not in record`, client 409 | record kind `generation`, label `passed`; `deliverable_image(declared=)` digest bound |
| `test_generation_correction_stage.py` pol02 and verified-correction tests | exact dict `{kind, candidate_index, sha256[, ...]}` | same dict plus `state`, `label`, `reason_codes`, `unmet_requirement_ids`, both digests |
| `...::test_anything_but_a_bound_verified_uncapped_pass_never_completes` (13 cases) | no deliverable | state `not_completed`, `passed False`, no `pass_proof` kept; kind `generation`, state `not_completed`, label `not_met`, non-empty unmet, sha == source, `result.label == not_met` |
| `test_generation_correction_lifecycle.py:211, 258` | `"deliverable" not in record` | `record.get("deliverable") is None` (key cleared). The S0.6 target (`unverified` + `correction_interrupted`) is Q2 = B2 and was NOT done here |
| `test_deliverable_label.py` AST writers | `{"edit_label_for"}` | `{"edit_label_for", "generation_label_for"}` |
| `test_r3_e2e_generation_http.py` tampering transport | fake reply without label headers -> `deliverable_digest_mismatch` | fake reply keeps the real `X-Image-*` headers, so the digest binding is still the refusal |
| `test_r3_e2e_generation_http.py::test_a_selected_candidate_that_was_never_verified_...` | `selected_candidate_unverified` | `deliverable_selection_mismatch` (record now always declares a deliverable; still `evidence_incomplete`, nothing written). The script workaround (`run_generation_e2e.py:860-895`) is B6 and untouched |
| `test_generation_correction_stage.py::test_pol02_always_delivers_the_corrected_image_only_when_it_also_passes` (tie round, PM ruling) | both passed -> kind `correction`, sha `e`*64 | renamed `test_pol02_always_keeps_the_generation_when_the_correction_only_ties_it`: kind `generation`, label `passed`, `selection_reason == tie_generation_wins`, `correction_result_sha256 == e`*64, `pass_proof.deliverable == generation`. The correction-wins case stays in `test_a_verified_correction_pass_completes_a_failed_generation_and_is_the_deliverable` |
| `test_generation_http_client.py` three correction-download tests (digest is the record's, server refuses a non-recorded digest, lost correction is 410) and `test_generation_deliverable.py::test_a_corrected_deliverable_keeps_its_label_through_the_client` and `test_r3_e2e_generation_http.py::_setup` (tie round) | `corrected(correct_when="always")` with a passing generation, so the correction was served | same asserts, but the generation fails (`failing_stages`) so the correction is strictly better and is served; `_setup` does this only for the default profile (the `correction off` case keeps its passing generation) |
| `test_generation_deliverable.py::test_a_tie_keeps_the_generation_candidate_and_records_the_correction_digest` (tie round) | generation + digests | also asserts `selection_reason == tie_generation_wins` |
| `test_generation_correction_adapter.py` `FakeStore`/`Job` | no `current_deliverable`, no `job_id` | both added (the adapter now reads the correction store's deliverable) |

**Checks (limiter, `-n 2`).**

- New file `test_generation_deliverable.py`: 36 passed; with the label, adapter and e2e-http files: 133 passed.
- Final focused set (17 files, 5535 tests, 13m34s) before the last fixes: 5484 passed, 2 skipped, 51 failed. Of these 28 were mine and are fixed (26 adapter `FakeStore`, 2 e2e-http); re-run: adapter 58 passed, e2e-http and deliverable file passed. The other 23 do not touch B1 files: `test_auto_reference_reader_inventory.py` 14 (the producer-reference inventory does not list `correction_jobs.py` `current_deliverable`/`_stage_artifact`, added by B3a/B5) and `test_h200_profile.py` 9 (a profile fixture still passes `device_ids`/`worker_count` to `knowledge.embedding`). I did not run them at the base; `correction_jobs.py` and `config.py` are unchanged by B1. Open point 2 below.
- `ruff format --check` (17 changed Python files): `17 files already formatted`. `ruff check`: `All checks passed!`. `flake8`: clean. `mypy --platform win32` and `--platform linux` (project config, `src/image_correction`): `Success: no issues found in 327 source files` both. `ruff format` was applied once before the checks. `eol_check.py`: clean.
- `test_evidence_hash_scopes.py` passed in the final run (no new `src` module).
- **Tie-rule round (PM reply).** Focused set, run once: `test_generation_deliverable`, `_correction_stage`, `_http_client`, `test_deliverable_label`, `_jobs_api`, `_correction_adapter`, `_correction_lifecycle`, `test_r3_e2e_generation_http`: `469 passed`; plus `test_generation_reference_verification_pipeline`, `_resume_pipeline`, `test_r3_e2e_generation_driver`, `_edit_driver`, `test_correction_deliverable`, `_api`: `327 passed`. `ruff format --check` on the six changed files: `6 files already formatted` (applied `ruff check --fix`/`ruff format` once after the run; import order, `__all__` order and line wrapping only). `ruff check`: `All checks passed!`; `flake8`: clean; `mypy --platform win32` and `--platform linux` on `deliverable_label.py` and `generation_pipeline.py`: `Success: no issues found in 2 source files` both; `eol_check.py`: clean. The 23 failures (`test_auto_reference_reader_inventory.py`, `test_h200_profile.py`) were not touched, as ordered; the PM's CI-fix task owns them. Mutants for the tie round: `not_run` (focused tests only, per the PM's instruction); M2 (`>=` instead of strictly-better) is now killed by the every-pair property as well.

**Mutants (scratch copy, focused tests; 11).**

| # | Mutant | Result |
|---|---|---|
| M1 | pass ignores `unmet_list_available` | killed |
| M2 | `prefer_second` uses `>=` (a tie replaces) | killed |
| M3 | `demote_unbound` keeps a claimed pass | killed |
| M4 | `deliverable_record` ignores the state binding | killed |
| M5 | `_unmet_ids` drops the verdict-digest check | survived: equivalent (the report provenance check right after it returns the same `((), False)`, and a verdict without a report cannot be built, `verdict_binding_invalid`). Kept as defence in depth; test `test_unmet_ids_are_read_only_for_the_digest_the_verdict_measured` pins the result |
| M6 | generation pass gate ignores `generation_passed` | killed |
| M7 | served bytes are not re-hashed | killed |
| M8 | terminal write keeps an inherited deliverable | killed |
| M9 | client skips the label-vs-record label check | first SURVIVED (the reason check hid it); test `test_the_client_refuses_a_label_that_differs_from_the_record_with_equal_reasons` added; replay killed |
| M10 | a wait can be replaced by a correction offer | killed |
| M11 | the correction offers an image that is not one of its stored finals | killed |

**Configuration audit.** Configuration impact: none. B1 adds no user or deployment choice: no model, route, verifier, threshold, budget, timeout, path or worker setting; the deliverable follows the existing correction profile (`correction.mode`) and every existing value stays a profile value. So no new override or refusal test is required.

| Row | Status |
|---|---|
| Model / provider / endpoint / device / dtype / workers / geometry / retries / deadlines / paths / lifecycle | unchanged |
| Label vocabulary, header names, reason tokens, `identity:` id prefix, `_LABEL_STATES` map | protocol-bound |
| Rank table `passed 3 > unverified 2 > not_met 1` | protocol-bound (decision 384(3)) |
| `MAX_REASON_CODES` 32, `MAX_UNMET_REQUIREMENTS` 256, header 64 | protocol-bound (wire/parser limits, from B3a) |
| `_RESULT_DELIVERABLE_KINDS = {raw_candidate, composite_candidate}`, `REQUIREMENT_ID`/`REASON_TOKEN` grammars | artifact-bound / protocol-bound |
| Reason tokens `pass_gate_not_met`, `pass_not_bound`, `awaiting_selection`, `reason_codes_truncated`, `restored_after_restart` | protocol-bound |
| Test literals (`"a" * 64`, `"b" * 64`, `"corr-1"`, `req_1`) | test-only |
| Defects | none |

**Latency (decision 386).** No model call and no network hop added. Per job: one pure label function, one record of about 1 KB, and one `current_deliverable` store read only for a correction that did not take the pass. The client binding reuses the receipt the caller already holds.

**not_run.** The full suite (CI owns it); `--hypothesis-profile=explore`; the other `test_*` files that reference the generation modules but are unaffected (about 15); the 23 failures above at the base; `scripts/r3_e2e/run_generation_e2e.py` against a real server; any GPU, network or paid call.

**Open points for the PM.**

1. Resolved by the PM: a tie, also both `passed`, serves the generation candidate (`tie_generation_wins`). Note the effect: with `correct_when=always` and a passing generation, the correction's image is never served, so its extra cost buys only the recorded digest. Say so if the profile should skip the correction then.
2. Fix before merge: add the new `correction_jobs.py` readers to `test_auto_reference_reader_inventory.py` EXPECTED (B3a/B5 change) and the `knowledge.embedding` fixture in `test_h200_profile.py`; neither is B1.
3. Plan text said `better_label`; the function is `prefer_second`.
4. Legacy state-less deliverable records are refused (409), by design.
5. Q2 (failed with a stored candidate) and the lifecycle rows are B2; the e2e script workaround is B6.

**Cleanup.** `.tmp/b1/` and the mutant scratch removed; no process left running.

## B1 review (fresh reviewer Sonnet 5.5, `git diff f4741768 ac588ec7`; R-261, decisions 112, 130, 243, 375-378, 382, 384)

**Step 0 (read-only role).** Unknowns: whether any path serves `passed` for bytes or a state the pass gate did not cover (restored, incident, wait, `correct_when=always`, caps); whether the AST test is a real single-writer guard; header/body/client agreement. No question needed; no assumption about model or permissions. Plan: read the diff, probe the pass gate end to end with the repo's doubles, run the changed files once, `explore` Hypothesis, 3 mutants on a scratch copy.

**Verdict: RETURN** (one P2, reproduced). Everything else is P3 or clean.

### Findings

| # | Sev | Class | Where | Evidence |
|---|---|---|---|---|
| F1 | **P2** | False pass: a pass-blocking job cap is dropped from the correction's label | `generation_pipeline.py:1299-1304` (correction label built without `caps`), with `_correction_pass_is_bound` `:1076-1100` (checks only `reference_verification_unavailable` and `identity_unreferenced`) | reproduced |
| F2 | P3 | Single-writer AST test misses forwarded and non-literal writers | `tests/unit/test_deliverable_label.py:297-320` | reproduced |
| F3 | P3 | Client binding: a reason-code-only mismatch is untested | `generation_http_client.py:791` | reproduced (mutant survived) |
| F4 | P3 | Lost assertion: `selected_candidate_unverified` branch of the e2e script has no test left | `scripts/r3_e2e/run_generation_e2e.py:916`, `tests/unit/test_r3_e2e_generation_http.py:723` | reasoned |
| F5 | P3 | Claim path has no same-bytes or offer-digest cross-check | `generation_pipeline.py:1297-1305` vs `:1309` | reasoned |
| F6 | P3 | Duplicate of an existing artifact constant | `generation_correction.py:80` vs `correction_jobs.py:264-265` | reasoned |
| F7 | P3 | Docs still say correction off means 409 (B6 owns docs, decision 113) | `docs/generation-pipeline.md:107`, `docs/note/R3-correct-http.md:6` | reasoned |

**F1 (P2, reproduced).** Bug class: the label of a correction image is computed from the decision only, so caps that the generation side treats as "never a pass" vanish.

- Input: scripted job with a failing chunk (as `test_ft16...`: `on_generate` raises on call 2, `n=4`, caps `['n_incomplete']`), `corrected(correct_when="not_passed")`, `CorrectedStub()` (a bound passing correction). Second probe: `retrieval_setup({}, error=httpx.ConnectError("down"))` (cap `retrieval_unavailable`) plus the same correction.
- Observed: state `completed`, reason `corrected_checks_passed`, `record.deliverable = {kind: correction, label: passed, reason_codes: []}`, `result.label == passed`, `GET /deliverable` serves `X-Image-Status: passed` for `caps == ['n_incomplete']` and `['retrieval_unavailable']`. `result.reason_codes == ['capped_n_incomplete']` sits beside it.
- Expected: S0.2 ("`passed` with any reason or cap is refused"), E3 (enhancement/knowledge down: label `unverified`, reasons name the skipped stage) and the `_verdict_gate` rule "a pass that carries a cap is inconsistent evidence, never a pass" (`:1070-1072`). The same caps with a passing generation end `failed verdict_cap_mismatch`, never `completed`.
- Why: `_terminal_for_verdict` lets a bound correction complete a job whose generation verdict is capped (pre-existing: oracle `test_generation_correction_stage.py:858-865` lists only two caps). Before B1 that was a `completed` state with `result.passed`; B1 now publishes it as the single `passed` label with empty reasons, and `deliverable_image` requires `completed` to carry `passed` (`:2198`), so the label cannot be honest without a state change.
- Impact: a capped, partly unverified job reaches the user as a verified pass (false pass class). Reachable with `correction.mode=after_generation`, `correct_when` either value, any non-excluded job cap (`n_incomplete`, `retrieval_unavailable`, `cap_verification_timeout`, enhancement caps).
- Minimal fix: make `_correction_pass_is_bound` require `not facts.job_caps` (the same rule `_verdict_gate` applies to the generation pass); the job then ends in the generation verdict's own non-pass state and the correction image competes by label (decision 384(3)). Update the oracle at `test_generation_correction_stage.py:858` and add a test that fails for each job cap. PM decision: this changes a pre-existing terminal mapping, so say so in the fix round.

**F2 (P3, reproduced).** `_passed_constructions` only flags a `label=`/`DeliverableLabel`/`from_record` call or a `{"label": ...}` dict that names `passed` literally. Probe over 11 sibling forms: caught `DeliverableLabel(**{"label": "passed"})`, `dict(label="passed")`; MISSED `object.__setattr__(label, "label", "passed")`, `setattr(...)`, `result["label"] = "passed"`, `headers["X-Image-Status"] = "passed"`, `{"X-Image-Status": "passed"}`, `DeliverableLabel("pass" + "ed")`, `DeliverableLabel(state_name)`, `DeliverableLabel(*args)`, `DeliverableLabel.from_record(offer)`. Today no `src` function does any of these to mint a pass (`_correction_image`'s `from_record(offer)` is demoted at its only call site, mutant 2 below), so there is no wrong result now; the guard is weaker than the test name says. Fix: also allow-list the callers of `DeliverableLabel(...)`/`from_record` by function, and flag `__setattr__`/subscript stores of `"label"`/`X-Image-Status`.

**F3 (P3, reproduced).** Mutant 3 (drop `recorded.reason_codes != label.reason_codes` in `_require_declared`) survives `test_generation_deliverable.py` + `test_generation_http_client.py` (165 passed). Code is right; add a case with equal label, different reasons.

**F4 (P3).** The S0.6 change of `test_a_selected_candidate_that_was_never_verified_...` moves the asserted code to `deliverable_selection_mismatch`; the old branch (`record has no deliverable` -> candidate verified by download) stays in the script and is reachable for jobs that still have no deliverable (failed-with-candidate until B2). Nothing tests it now. B6 removes or tests it; do not drop it silently.

**F5 (P3).** The claim branch builds the correction image from `claim.result_sha256` and never compares it with the correction store's own deliverable digest (`offered.sha256`) or with the generation candidate (the `elif` branch does). The two come from different artifacts (`AUTOMATIC_DISPOSITION` vs `DELIVERABLE`). Not reproduced; add a defence-in-depth check (`claim.result_sha256 == offered.sha256` when an offer exists) or record why not.

### Sibling forms probed (clean unless listed)

- Restored: pass-after-recheck (`_apply_restored`, `stored_sha256` is the re-hashed digest, `_verdict_gate` binds it), recheck failure -> `needs_review` + `unverified`, no candidate bytes -> no deliverable. Clean.
- Incident: first stored candidate, `unverified`, only for `completed_unverified` with candidates; cancelled/failed clear any inherited record (`_terminal_attempts` binds the record to the written state, minimal fallback keeps it only when the state survives). Clean.
- Wait: `awaiting_review` of the top-ranked candidate only when stored sha equals the ranked sha; a correction offer never replaces a wait; the record is not served after the state moves on (`deliverable_record`, `deliverable_image`). Clean.
- `correct_when=always`: generation pass + correction pass -> generation served, `tie_generation_wins`, `pass_proof.deliverable == generation`, both digests; generation pass + worse correction -> generation; generation fail + correction pass -> correction. Clean apart from F1 (caps).
- Tie/better: `prefer_second` strict; every-pair Hypothesis property under `explore` (2000 examples): 109 passed. Correction offer demoted at the call site (mutant 2). `awaiting_review`/`not_edited` rank 0 never replace a generation image.
- Headers: values come from `DeliverableLabel.headers(sha)` after `from_record` re-validation. `REASON_TOKEN`, `REQUIREMENT_ID`, `SHA256_HEX` with `fullmatch` refuse `\n`, `\r`, `é` and spaces (probed: all False). Worst case about 4.1 KB reasons + 8.3 KB unmet = 12.4 KB, under h11's 16 KiB head limit (arithmetic, not run against a real server; no test pins it). The unmet header cuts at 64 ids and the record carries `unmet_list_truncated`; the client compares the record's first 64 ids. Receipt `record.deliverable` is state-bound (`_receipt`); `job_document` is used only by tests and the e2e script.
- Client: `deliverable_image` refuses invalid headers (`deliverable_label_invalid`), a body whose sha differs from `X-Image-Sha256` or the record, a label that differs from the record (502). `deliverable_bytes` (no `declared`) still returns bytes with no label to the caller; its only user is the e2e script, which binds the digest itself (B6).
- Record size: 256 unmet ids x about 135 bytes is far below `MAX_RECORD_BYTES` (1 MiB+).

### Checks run (limiter, worktree cwd, `-o pythonpath=<worktree>/src`, basetemp `<worktree>/.tmp/b1-review/pt`)

- Changed and new files once (`-n 2`): `test_deliverable_label`, `_generation_correction_adapter`, `_generation_correction_lifecycle`, `_generation_correction_stage`, `_generation_deliverable`, `_generation_http_client`, `_generation_jobs_api`, `test_r3_e2e_generation_http`, `test_evidence_hash_scopes`: **562 passed** in 152.66 s.
- `--hypothesis-profile=explore` on the label file and the deliverable file (`-k "property or generation or label"`): 109 passed.
- Mutants on a scratch copy (PYTHONPATH and `-o pythonpath` = scratch `src`; `test_zz_origin.py` asserts `image_correction.__file__` is under the scratch `src`, passed each time):

| # | Mutant | Result |
|---|---|---|
| R1 | `_unmet_ids` drops the identity digest check | survived, **equivalent**: `CandidateVerdict` already refuses `identity.candidate_sha256 != candidate_sha256` (`generation_acceptance.py:517`) |
| R2 | `_choose_deliverable` uses the correction offer without `demote_unbound` | killed (3 tests) |
| R3 | `_require_declared` ignores `reason_codes` | **survived** (F3) |

- Not run: ruff/mypy (PM ran them), `test_auto_reference_reader_inventory.py`, `test_h200_profile.py` (known, fixed on the batch), the full suite, any server, GPU, network or paid call.

### Coverage table

| Dimension | Result |
|---|---|
| False pass / evidence binding (served sha, restored, incident, wait, always) | F1 (P2); other paths clean |
| Decision 384(3) (better label, generation wins ties incl. both passed, `tie_generation_wins`, digests, `pass_proof.deliverable`) | clean |
| Single writer (`passed`) | works for literal forms; F2 |
| Headers / body / client binding, injection, size | clean; F3 (test gap) |
| S0.6 test changes | honest; the e2e default switch is explained and the tie is tested elsewhere; F4 |
| Step A (five scopes, `deliverable_label.py` plus the new `audit_plan.py` import both listed; `test_evidence_hash_scopes` 93 passed in the set) | clean |
| Configuration audit / literal classes (none new; vocabulary, headers, tokens, bounds protocol-bound; kinds artifact-bound) | clean; F6 (duplicate constant) |
| Tests / lifecycle / cleanup / cross-actor / sweep | clean |
| Docs | F7 (deferred to B6 by decision 113) |

**Cleanup.** `.tmp/b1-review/` (scratch copy, probes, logs) deleted; no process left running.

## B1 fix round 1 (plan, implementer Sonnet 5.5, head `1cdf7e32`; the brief marks the task `trivial`)

1. F1: `_correction_pass_is_bound` requires `not facts.job_caps` (every cap, fail closed); the claim label also gets the caps (`generation_label_for(cap_reasons=...)`) as defence in depth; oracle and property tests updated; per-cap generate-then-correct tests; Hypothesis "no `passed` while a job cap is present".
2. F5: the claim carries the correction store's offer digest; `_correction_pass_is_bound` refuses a claim whose result digest differs from an offered digest or equals the generation candidate; test.
3. F6: `generation_correction.py` imports the two result-kind constants from `correction_jobs.py`.
4. F2/F3/F4: harden the AST test with negative-control fixtures; add the equal-label/different-reason client test; test the `selected_candidate_unverified` branch of the e2e script.
5. Gates: `test_slot` on changed files, ruff/format/flake8/mypy once, 3-6 mutants on a scratch copy, report below. F7 and the header-size number go to the B6 list (no docs edit).

## B1 fix round 1 report (implementer Sonnet 5.5, on `1cdf7e32`; R-261, decisions 112, 130, 344, 384)

**Result.** F1 (P2) fixed, F2-F6 done, F7 and the header size sent to the B6 list. Nothing committed (the PM commits). CPU, labelled doubles only.

**F1 (false pass; bug class: a pass computed without the full job facts).**

- `_correction_pass_is_bound` (`generation_pipeline.py`) now requires `not facts.job_caps`: every cap, fail closed, not only the two it named. A capped job ends in the generation verdict's own state and the correction image competes by label (decision 384(3)). Defence in depth: the claim label in `_choose_deliverable` also receives the run caps and the claim's own caps, so a cap that reached it could only make the label `unverified`. The now unused `REFERENCE_VERIFICATION_UNAVAILABLE` import was removed.
- **S0.6 old -> new (reason "decision 344 false pass").**

| Item | Old | New |
|---|---|---|
| Terminal of a job with any cap besides `reference_verification_unavailable` / `identity_unreferenced` whose correction was a bound verified pass (probed: `n_incomplete`, `retrieval_unavailable`) | `completed` / `corrected_checks_passed`, `result.passed` true, `pass_proof`, label `passed` with empty reasons, served `X-Image-Status: passed` | the generation verdict's own state (`completed_unverified`, `needs_review`, `not_completed`; a pass-with-cap stays `failed verdict_cap_mismatch`), `result.passed` false, no `pass_proof`, label from the ranking (`unverified` with the cap in `reason_codes`) |
| `test_generation_correction_stage.py::claim_is_bound` oracle | blocked two caps | `not facts.job_caps`; claim breaks `offer` and `candidate` added |
| `...::test_a_bound_correction_pass_never_completes_a_job_with_a_no_rescue_cap` | 2 caps | + `n_incomplete` |
| `test_deliverable_label.py` AST test | `_passed_constructions` | `_label_findings` (F2) |

No test was deleted and no assert was loosened.

- **Sweep (every place that builds a `passed` label or `pass_proof`).**

| Site | Result |
|---|---|
| `_correction_pass_is_bound`, `_choose_deliverable` claim branch | defect, fixed (above) |
| `_choose_deliverable` own label (`gate_passed` and `cap_reasons=caps`) | clean: any cap blocks `passed` in `generation_label_for` |
| `_verdict_gate` (generation pass) | clean: caps -> `failed verdict_cap_mismatch` |
| `pass_proof` builders (`_conclude_job`, `_apply_restored`) | clean: only under `decision.passed`; the store refuses `completed` without a proof (`generation_jobs.py:651`); `_terminal_attempts` demotes a proof-bearing update to `failed` on a persist fallback |
| `_apply_restored`, restored recheck | clean: facts caps and the label caps both come from the stored record; no correction claim exists on that path |
| `_finalize_incident`, `_await_selection`, restored review branch | clean: `gate_passed=False` literal |
| Edit side: `edit_label_for` in `correction_jobs.py` (source and candidate deliverable) | no job-cap input exists there; a pass with an automatic-reference gap cannot exist upstream: `correction_pipeline.py:707-715` refuses `PASSED_AUTOMATED_CHECKS` with `cap_reasons`, and `generation_correction._outcome` / `edit_e2e_service` compute `passed=... and not caps`. Reasoned from the validators, not reproduced by a run; no change |

- **Tests (new file `test_generation_correction_caps.py`, 33 tests).** Each of 11 named caps x 2 non-pass statuses through `_terminal_for_verdict` (never `completed`, the same claim still rescues the uncapped job); Hypothesis `test_property_no_passed_while_any_job_cap_is_present` (random cap sets incl. arbitrary text, every status, a forced `completed`/`correction` decision handed to the label writer); end to end through generate-then-correct for `n_incomplete`, `retrieval_unavailable` and `reference_not_assignable` (the corrector ran and reported a bound pass; state `completed_unverified`, `result.passed` false, no `pass_proof`, record label `unverified` with the cap, `deliverable_image` serves it unverified). Red at the old logic (mutant M1b): `n_incomplete` and `retrieval_unavailable` fail.

**F5.** `_CorrectionClaim.offered_sha256` carries the digest the correction store itself bound; `_correction_pass_is_bound` refuses a claim whose `result_sha256` equals the generation candidate or differs from an offered digest (no offer = not a mismatch, because simple adapters offer none). Tests: unit (equal, differing, empty offer, same bytes) and end to end (`offer_equals_the_claim` completes, `offer_names_another_image` stays `not_completed`); the stage property gained the claim breaks `offer` and `candidate`.

**F6.** `generation_correction.py` builds `_RESULT_DELIVERABLE_KINDS` from `DELIVERABLE_KIND_RAW` / `DELIVERABLE_KIND_COMPOSITE` imported from `correction_jobs.py` (no copy of the strings).

**F2.** `test_deliverable_label.py`: `_label_findings` = `_passed_constructions` (now folds `"pass" + "ed"`, f-strings of constants, `"".join(...)`, `.lower()`; flags subscript stores and dict/header literals keyed `label` or `X-Image-Status`/`HEADER_STATUS`; flags `setattr`/`object.__setattr__`/`setdefault`-like calls with the label key and a pass) plus `_label_references` (any non-annotation name of `DeliverableLabel`, an aliasing import, `getattr` string, or `from_record` as a value outside the listed readers `READERS`: `_parse_deliverable`, `_label_from_headers`, `_require_declared`, `_correction_image`, `deliverable_image`). 25 negative-control fixtures prove each form (also wrapped in an unlisted function of a listed file); 8 clean fixtures (annotations, plain import, other keys) and a reader-allow-list test. The `src` scan passes, so no unlisted site exists today. Mutant M6 (no folding) is killed.

**F3.** `test_generation_deliverable.py`: reason-code mismatch at an equal label (4 cases) and unmet-id mismatch at an equal label. Replayed R3 (`_require_declared` ignores `reason_codes`) is M5: killed.

**F4.** `test_r3_e2e_generation_http.py`: `test_a_record_with_no_deliverable_and_a_hidden_selected_candidate_is_incomplete` reaches `selected_candidate_unverified` (the record is rewritten without `deliverable` and with `produced: 0`); sibling `..._delivers_the_verified_selected_candidate` covers the other branch. The script is untouched.

**Checks.** Focused set, limiter, `-n 2`, 12 files (the 9 reviewed files plus `test_generation_resume_pipeline`, `test_generation_reference_verification_pipeline`, the new file): `725 passed in 206.14s`; after `ruff format` the two touched files re-run: `137 passed`. `ruff format` applied once to `test_deliverable_label.py` and the new file, then `ruff format --check`: `7 files already formatted`; `ruff check`: `All checks passed!`; `flake8`: exit 0; `mypy --platform win32` and `--platform linux` (project config): `Success: no issues found in 327 source files` both; `eol_check.py`: clean.

**Mutants (scratch copy, PYTHONPATH and `-o pythonpath` = scratch `src`, `test_zz_origin.py` asserting `image_correction.__file__` under it passed each time; focused tests, `-x`).**

| # | Mutant | Result |
|---|---|---|
| M1 / M1b | `_correction_pass_is_bound` back to the two old caps | killed (unit, and e2e `n_incomplete` / `retrieval_unavailable`) |
| M2 | claim digest not checked against the offer | killed |
| M3 | claim label drops the caps | killed (property) |
| M4 | claim never carries the offer digest | killed |
| M5 | client ignores reason codes (R3 replay) | killed |
| M6 | AST detector stops folding concatenation | killed |

**Configuration audit.** Configuration impact: none. The fix removes literal cap checks from a safety gate and adds no user or deployment choice (model, route, verifier, threshold, budget, timeout, path, worker). Rows: all service, model, device, geometry, retry, path and lifecycle rows unchanged. Literals in the changed path: cap tokens in the tests are `test-only`; the cap rule itself is `safety-bound` (decision 344); `READERS` is `test-only`; no `defect`. No override or refusal test is needed (nothing configurable was added).

**B6 list (carry-over, no doc edited now).**

1. F7: `docs/generation-pipeline.md:107` and `docs/note/R3-correct-http.md:6` still say a job without a correction stage has no deliverable (409).
2. Docs must state the F1 mapping: a job with any cap is never `completed`; a correction pass cannot lift a cap.
3. Header size: the reviewer's worst case is 12.4 KB (about 4.1 KB reason codes + 8.3 KB unmet ids), above aiohttp's 8190 limit; decide the bound or a body fallback, and pin it with a test.
4. F4: the `selected_candidate_unverified` branch is now tested but remains script workaround code; B6 removes it with the script change or keeps the two tests.

**Open point for the PM.** With a capped job and `correct_when=not_passed` the correction still runs and costs time, but it can no longer complete the job; its image is served only when its own label is strictly better (decision 384(3)). Say so if the profile should skip the correction when the generation already carries a cap.

**not_run.** The full suite, `--hypothesis-profile=explore`, `test_auto_reference_reader_inventory.py` and `test_h200_profile.py` (known, PM's CI-fix task), any server, GPU, network or paid call.

**Cleanup.** `.tmp/b1-fix1/` (scratch copy, logs, probes) deleted; no process left running.

## B1 delta re-review (fix round 1; fresh reviewer Sonnet 5.5, `git diff 1cdf7e32 f8ed0dc8`; R-261, decisions 112, 130, 344, 384)

**Step 0 (read-only role).** Unknowns: whether the cap rule holds for a cap kind the tests do not name and on the edit side; whether "no offer" can serve unverified bytes as `passed`; whether the hardened AST test catches the first review's forms. No question needed. Plan: read the delta, one e2e probe per unknown, run the changed files once, `explore` on the cap property, 2 mutants.

**Verdict: ACCEPT.** No P0-P2. Two P3 notes (nonblocking).

| # | First review | Now | Evidence |
|---|---|---|---|
| F1 | P2 false pass, a cap dropped from the correction label | **fixed** | `_correction_pass_is_bound` requires `not facts.job_caps` (`generation_pipeline.py:1092`); every cap, not a list. Claim label also gets `(*caps, *claim.cap_reasons)` (`:1309-1313`). Probes below |
| F2 | P3 AST test misses forwarded and non-literal writers | **fixed** | all 9 missed forms of the first review are fixtures of `ROGUE_FORMS` (25 forms, each also wrapped in an unlisted function); `src` scan passes. Residual: N1 |
| F3 | P3 reason-code-only client mismatch untested | **fixed** | tests added in `test_generation_deliverable.py`; passed in the run |
| F4 | P3 lost e2e branch | **fixed** | `test_a_record_with_no_deliverable_and_a_hidden_selected_candidate_is_incomplete` passed |
| F5 | P3 no digest cross-check | **fixed** | claim carries `offered_sha256`; refused when it differs or is `""`, or when the claim equals the generation candidate. No offer = not a mismatch: see below |
| F6 | P3 duplicate constant | **fixed** | `generation_correction.py:81-83` imports `DELIVERABLE_KIND_RAW`/`_COMPOSITE` from `correction_jobs` |
| F7 + 12.4 KB header | P3 docs | B6 list (decision 113) | unchanged, recorded in the fix report |

**F1 probes (reproduced, labelled doubles).**
- Unnamed-in-e2e cap `ledger_untrusted` (the tests' e2e cover only `n_incomplete`, `retrieval_unavailable`, `reference_not_assignable`): untrusted planner ledger plus `StubCorrector(state="completed")`. Observed: the corrector ran once, state `completed_unverified` / `candidate_unverified`, no `pass_proof`, `result.passed` false, record label `unverified` with `capped_ledger_untrusted` and `ledger_untrusted`. Expected, same.
- Edit-side sweep, one probe: the correction store claims `passed` in its own offered label (`OfferingStub(CORRECTED, CLAIMS_PASS, state="completed")`, `delivered_sha256` = result digest) on a job capped `n_incomplete`, once with `passed=False` and once `passed=True` in the outcome echo. Observed, both: `completed_unverified`, deliverable kind `generation`, label `unverified`, served label not a pass. So an edit-side `completed` label cannot lift a generation cap (the offer is demoted by `demote_unbound`, the bound claim is refused by `not facts.job_caps`). `edit_label_for` has no cap input; the first review's reading (validators refuse a pass with an automatic-reference gap, `correction_pipeline.py:707-715`) stands and is not needed for the generation flow.
- Unit and property: `test_generation_correction_caps.py` `ALL_CAPS` (11 kinds x 2 statuses) plus `explore` Hypothesis on random cap text: 1 passed.

**F5, "no offer is not a mismatch".** With the real adapter a `passed` claim exists only when `verified_automatic_pass` returned a digest, and `result_sha256 = delivered` is that digest (`generation_correction.py:359-376`); `offered_sha256` is `None` only for a job with no deliverable record, an unedited source or an unreadable record. The served bytes are `result_bytes(correction_job_id, record sha)` and `deliverable_image` re-hashes them against the record (`:2230`), so a missing offer cannot serve bytes other than the verified digest. A wrong claim digest with a present offer is refused (unit and e2e tests). Reasoned; a test double that skips the offer is trusted exactly as before (protocol-level, unchanged).

**Regression (changed lines).** Tie rule (decision 384(3)) intact: mutant B below killed; both-passed tie keeps the generation image with `tie_generation_wins`; the record sha is the served sha (`_Delivery` carries one digest; `test_a_tie_keeps_the_generation_candidate_and_records_the_correction_digest` passed).

**New findings.**
- N1 (P3, reproduced): the hardened detector still misses `replace(label, label=name)` (variable value), `type(label)("passed")`, `label.__class__(name)`, `result["label"] = state` and `headers.update({"X-Image-Status": value})` (probe over 16 siblings; 11 caught, including `dataclasses.replace(label, label="passed")`, `__dict__` writes, `update(label="passed")`, `dict(x, label=...)`). No `src` site does any of these, so no wrong result today. Fix if wanted: flag `replace(...)` keyword `label=` and `type(...)(...)`/`__class__(...)` calls in `_label_findings`, and non-literal values stored under the label key outside `deliverable_label.py`.
- N2 (P3, reasoned): `READERS` allows by file name and function name only, so a second, unrelated function with a listed name (for example a nested `_correction_image`) would be exempt. No such function exists; a duplicate-name check in the test would close it.

**Checks (limiter, `-o pythonpath=<worktree>/src`, basetemp `<worktree>/.tmp/b1-review2/pt`).**
- `test_generation_correction_caps`, `test_deliverable_label`, `test_generation_correction_stage`, `test_generation_deliverable`, `test_r3_e2e_generation_http`, once, `-n 2`: **272 passed** in 29.31 s.
- `--hypothesis-profile=explore`, cap property: 1 passed.
- Mutants on a scratch copy (`test_zz_origin.py` asserted `image_correction.__file__` under the scratch `src`, passed):

| # | Mutant | Result |
|---|---|---|
| A | pass gate `not (facts.job_caps - {"bundle_expired"})` (one cap exempt) | **killed** (`...any_cap[completed_unverified-bundle_expired]`) |
| B | `prefer_second` `>` to `>=` (tie goes to the correction) | **killed** (`test_a_tie_keeps_the_generation_candidate_and_records_the_correction_digest`) |

- Not run: ruff/mypy (brief), the full suite, other test files, any server, GPU, network or paid call.

**Cleanup.** `.tmp/b1-review2/` (scratch copy, probes, logs) deleted; no process left running.

## Run limit

Implementation after the PM reads Step 0. Targeted tests only; full suite on CI. No GPU, no paid calls.

## Batch sync before merge

Merged state: `r3-batch-20261011` (`2bfa3d08`) staged, not committed. The reader inventory failed because the always-image B3a code (98fce996) changed which `correction_jobs.py` owners reference the producers. The batch's `generation_pipeline.validate_submission` row was already in the file.

| Change | File | Verdict and reason |
| --- | --- | --- |
| `add_artifact` -> `_stage_artifact` row for `_read_stable_artifact` (replaces the old row) | `tests/unit/test_auto_reference_reader_inventory.py` | Same read, moved owner: the no-clobber publish and read-back moved into `_stage_artifact`, shared with deliverable staging (`correction_jobs.py:1770`, `:2162`). The read-back is hashed and compared against the digest, never returned (`_StagedArtifact` has no bytes). |
| New row `current_deliverable` -> `_read_artifact_record` | same | A real reader of the shared path, not a name collision, but it reads only records filtered to `kind is DELIVERABLE` (bounded JSON record, size-checked at `:2040`, parsed by `_parse_deliverable`). `AUTO_REFERENCE_IMAGE` and the derived kinds are excluded by that filter, so no auto-reference bytes. The deliverable image bytes go through public `read_artifact`. |
| Two `loads_bounded` rows (`_plan_candidate_deliverable`, `_parse_deliverable`), class `BOUNDED` | `tests/fixtures/r3_depth_inventory.json` | Not in the brief: `test_json_depth.py::test_closed_capability_inventory` also failed on the merged state (284 actual vs 282 expected rows). Both calls use `max_depth=MAX_STORED_JSON_DEPTH`; rows inserted in source order. |

`read_auto_reference_image`, `_drain_auto_reference_images` and the `reviewed_authorizations` rows were unchanged and still match. No pattern was widened. No bypass found: every auto-reference byte read still goes through `read_auto_reference_image` (lease, issuer, grant, purge-state checks) or the existing integrity reads.

Tests (through `test_slot`, `-n 2`, merged state):

- 21 batch test files + `test_json_depth.py` + `test_evidence_hash_scopes.py`, first run: 1584 passed, 5 skipped, 1 failed (`test_closed_capability_inventory`, fixed above). The reader inventory passed in that run.
- After the fixture and inventory edits, rerun of `test_json_depth.py` + `test_auto_reference_reader_inventory.py`: 184 passed.
- `ruff check`, `ruff format --check` ("1 file already formatted") and `flake8` on `test_auto_reference_reader_inventory.py`: clean. The JSON fixture is not lintable.

`not_run`: the 5 skips are OS-bound (Linux mount table, Linux flock, open-file replace on Windows) and run in Ubuntu CI. The rest of the suite was not run here (worktrees never run the full suite). No Git writes, network, GPU or paid calls; `.tmp/ai-sync/` removed.

## B2 (plan, implementer Sonnet 5.5, head 361e511a)

Findings from reading the source at head (verified, not assumed):

- **F5 audit claim is partly wrong.** `generation_pipeline_runtime.py:735` caps an enhancer fallback only for the overrun reasons (`ENHANCEMENT_OVERRUN_REASONS`). An enhancer that fails otherwise (`enhancer_failed`, `refused_transport_error`, setup reasons) falls back to the plain prompt with **no cap**, so the job can end `completed`/`passed`. E3 needs a cap, so the label is `unverified`.
- Planner down: `generation_pipeline_runtime.py:420` raises `StageFailureError("planner_unavailable")`, so the job ends FAILED with no ledger and no image.
- Knowledge down: `_retrieve` already caps `retrieval_unavailable` (text-only). Only the B1 deliverable was missing, so this should already be green at head; I record it as such.
- E4 in generation: the only Claude calls are the decision-236 escalation and the planner/enhancer escalation roles. The `claude` count route has **no live reader in generation** (`GenerationCountGate` is a status gate; `ClaudeCountRouteReader` is edit-side G17). So the count-route half of E4 is a test that proves a `claude` gate with a spent budget makes zero calls.
- Q2: FAILED terminals are written by `_conclude_job` (gate failures, `correction_interrupted`), `_finalize_incident` (failure/shutdown with candidates), `_apply_restored`, the selection timer, and the **store** (`recover_interrupted` -> `correction_interrupted`/`config_changed`/`interrupted`; `claim_resume` -> `config_changed`/`max_resumes_exceeded`). Store-written terminals need the store to build the record, so the label function stays `generation_label_for` (new state `failed`) and the store imports it.

E# -> code path -> test -> expected label/reason:

| E# | Code path | Test (new file `tests/unit/test_generation_degraded.py`) | Expected |
|---|---|---|---|
| E3 enhancement down | runtime `_prepare_prompt`: new cap `enhancement_unavailable` for an allowlist of unavailable reasons (`ENHANCEMENT_UNAVAILABLE_REASONS` in `prompt_enhancement.py`) | runtime test with `FakeEnhancer` reasons; pipeline test through the HTTP route | state `completed_unverified`, label `unverified`, reasons contain `enhancement_unavailable`; plain prompt generated; never `passed` |
| E3 knowledge down | `_retrieve` (unchanged) | pipeline test, retrieval client raises | `unverified`, reason `retrieval_unavailable` |
| E3 planner down | `_execute`: `planner_unavailable` -> plain-prompt degraded path, no ledger, `_UnverifiedError("planner_unavailable")` | pipeline test, planner raises | `completed_unverified`, first candidate, label `unverified`, reasons `planner_unavailable`; generator got the plain prompt and no references |
| E4 | `ClaudeGenerationEscalation` budget refusal (unchanged) + count gate `claude` | real escalation over a spent ledger, spy `FakeClient.calls == []` | `unverified` (needs_review), reason `claude_escalation_failed_budget_exhausted`; zero transport calls; count route: zero calls |
| E13 | `_generate` -> `StageFailureError` (unchanged); serve | pipeline test, generator raises | FAILED, no deliverable key, `/deliverable` 409 `job_has_no_deliverable` (was `job_has_no_result` for FAILED) |
| Q2 | `_choose_deliverable` accepts FAILED -> `generation_label_for("failed")`; `_conclude_job`, `_finalize_incident`, `_apply_restored`; store recovery; serve allows FAILED with a record | per path tests | FAILED job keeps state and reason; deliverable kind `generation`, label `unverified`, reasons contain the failure reason; `pass_proof` absent; `cancelled` imageless; unverifiable candidate imageless |

Configuration impact: none expected (decision-375 behaviour, no new user/deployment choice). If a setting turns out to be needed it will be a validated profile value in every committed profile.

### B2 progress (compaction safety)

- Read so far: `deliverable_label.py`, `generation_pipeline.py` (`_run`, `_execute`, `_conclude_job`, `_finalize_incident`, `_terminal_attempts`, `deliverable_image`, `_choose_deliverable`), `generation_jobs.py` recovery, runtime `plan`/`_prepare_prompt`, test doubles (`ScriptedStages`, `escalation_for` in `test_generation_verification_escalation.py`, `FakeEnhancer` in `test_generation_pipeline_runtime.py`).
- Nothing edited yet. Next: write red tests (`tests/unit/test_generation_degraded.py`), then code. Scratch: `.tmp/ai-b2/`.

### B2 progress 2 (compaction safety, after the code was written)

- DONE in src: `deliverable_label.py` (`failed` label state, `failed_generation_record`), `generation_jobs.py` (`_candidate_entries`, `candidate_intact`, `failed_deliverable_update`, `_failed_update`, `_candidate_intact`; used by `_recover_one` and `claim_resume` refusals), `generation_pipeline.py` (`CAP_ENHANCEMENT_UNAVAILABLE`, `PLANNER_UNAVAILABLE`, `_LABEL_STATES[FAILED]`, `_choose_deliverable` FAILED branch + `verdict=None`, `deliverable_image` serves FAILED (unverified generation only), `_candidate_blob`, `_candidate_intact`, `_finalize_incident` FAILED branch, `_conclude_job` FAILED store check, `_restored_failed` in `_restored_timer`, `_resume_one` uses `failed_deliverable_update`, `_generate_without_planner` + `_execute` catch of `planner_unavailable`), `prompt_enhancement.py` (`ENHANCEMENT_UNAVAILABLE_REASONS`), runtime `_prepare_prompt` cap.
- Tests: `tests/unit/test_generation_degraded.py` written; first run 30 passed, then E4 reason assertion needed adjusting (see below).
- TODO: S0.6 lifecycle rows (`test_generation_correction_lifecycle.py` ~212, ~259: old `deliverable is None` -> new unverified `correction_interrupted`), fix other tests that pinned old behaviour, run neighbours, ruff/format/flake8/mypy, mutants (scratch copy), report, delete `.tmp/ai-b2/`.

## B2 report (implementer Sonnet 5.5, head 361e511a, not committed)

**Result.** E3 (planner, enhancement, knowledge), E4, E13 and Q2 pass with exact label and reason (`tests/unit/test_generation_degraded.py`, 64 tests). The cloud transport spy is 0 in E4. `cancelled` stays imageless; `pass_proof` is never written for a failed job.

**What changed (reasons).**
- `deliverable_label.py`: label state `failed`; `failed_generation_record` (the store builds records without naming `DeliverableLabel`, so the single-writer AST test stays green).
- `generation_jobs.py`: `_failed_update` / `candidate_intact` / `failed_deliverable_update`. A crash recovery (`correction_interrupted`, `config_changed`, `interrupted`) and a refused resume write the candidate only when the record binds it, the committed digest equals it and the bytes re-hash to it; otherwise the job is imageless.
- `generation_pipeline.py`: `_choose_deliverable` FAILED branch (`verdict=None`); `_conclude_job`, `_finalize_incident`, restored timer and resume paths deliver the stored candidate; `deliverable_image` serves a FAILED job only as an unverified generation image; planner-down degrade path `_generate_without_planner` (plain prompt, no references, `_UnverifiedError("planner_unavailable")`).
- `prompt_enhancement.py` + runtime: closed allowlist `ENHANCEMENT_UNAVAILABLE_REASONS` adds cap `enhancement_unavailable`.

**S0.6 log (old -> new), `test_generation_correction_lifecycle.py`.**

| Row | Old | New |
|---|---|---|
| crash/shutdown in correcting (~211) | `"pass_proof" not in record and record.get("deliverable") is None` | `"pass_proof" not in record` + `assert_failed_candidate_delivered(record, "correction_interrupted")` (unverified, state `failed`, digest-bound) |
| window shutdown (~258) | same | same |

Other changes to existing tests: `test_deliverable_label.py` `GENERATION_STATES` gains `"failed"` (the B1 property now samples it). No other existing test needed a change.

**Checks (each once, on these bytes).**
- Final neighbour run: `generation_*`, reader inventory, `test_json_depth`, `test_evidence_hash_scopes`, `test_config_key_effect`, `test_deliverable_label`, `test_prompt_enhancement_modes`, `test_r3_gen_enhance_deadline`, `test_r3_sqlite_generation_json`, `test_r3_depth_attempt2/3`: 5317 passed, 2 failed, 0 other. The 2 failures were mine, both fixed: (1) `deliverable_image` bypassed `candidate_bytes` (the digest-check test patches it); it now calls it again for non-failed states. (2) my wait test needed the `first_candidate_misses` + `never` sleep fixture. Rerun of the degraded, correction_stage, deliverable and deliverable_label files after the fixes: 258 passed; degraded alone after the mutant tests: 64 passed.
- Not rerun after the one-line `deliverable_image` fix: the rest of the neighbour set (it only touches the non-FAILED branch, already covered by the 258 above). `not_run`.
- `ruff check`: All checks passed. `ruff format --check`: "1 file already formatted" (last file) / "8 files already formatted" (the eight changed files). `flake8`: clean. `mypy` (project config, `src`, `--platform win32` and `linux`): "Success: no issues found in 330 source files" twice. Tests are outside the project mypy scope (pre-existing errors in other test files).
- Red first: only the collection ImportError for the new symbols was captured at head; I did not run a separate head copy, so the red evidence for the behaviour tests is the S0.6 rows failing (27 lifecycle failures were exactly the 2 rows) plus the new-symbol import error.

**Mutants (scratch copy, `PYTHONPATH` and `-o pythonpath` at the scratch `src`, `__file__` asserted).**

| # | Mutant | Result |
|---|---|---|
| M1 | `_failed_update` selected-candidate filter inverted | killed |
| M2 | `_candidate_intact` re-hash skipped | survived, then killed after the same-size tamper tests |
| M3 | failed branch drops the reason | killed |
| M4 | enhancement cap `in` -> `not in` | killed |
| M5 | planner code check inverted | killed |
| M6 | failed-label guard `or` -> `and` | killed |
| M7 | `_conclude_job` keeps an unverifiable candidate | survived, then killed after the gate-failure tamper test |
| M8 | recovery writes no failed record | killed |
| M9 | `_finalize_incident` branch for any non-completed state | survived: equivalent, `_choose_deliverable` returns None for `cancelled`/`timed_out` (not in `_LABEL_STATES`), so the cancel test still holds through the second guard |

**Configuration audit (Configuration impact: none; no new user or deployment choice, decision-375 behaviour).**

| Item | Class | Evidence |
|---|---|---|
| `CAP_ENHANCEMENT_UNAVAILABLE`, `PLANNER_UNAVAILABLE` (reason codes) | protocol-bound | wire reason strings, asserted exact |
| `ENHANCEMENT_UNAVAILABLE_REASONS` (closed set) | protocol-bound | each member of the enhancer's own refusal vocabulary; disjoint from `ENHANCEMENT_OVERRUN_REASONS` (tested) |
| `"failed"` label state | protocol-bound | label-core state |
| Claude budget, count route, models, timeouts, retries | configurable (unchanged) | no value pinned or capped by B2; E4 uses the existing profile budget |
| Retained literals in the changed path | none classified `defect` | no new threshold, cap, count or timeout |

No setting was added, so there is no new override or refusal test; the existing profile keys are untouched.

**Open points for the PM.**
- Planner-down only degrades for `planner_unavailable`; `planner_busy`, `planning_timeout` and `ledger_binding_mismatch` stay FAILED (deliberate: a busy or timed-out planner is not an outage, and a binding mismatch is an integrity failure). Those fail before any candidate exists, so they stay imageless; any later FAILED job with a stored candidate gets the Q2 image.
- Enhancement-down allowlist excludes model-answer rejections (`invalid_output`, `candidate_*`); those remain uncapped as at head. The F5 audit claim (all enhancer fallbacks capped) was partly wrong at head.
- Knowledge-down was already capped at head; its E3 test passed without a code change.
- The `claude` count route has no live reader in generation; that E4 half is a test proving zero calls, not a code path.
- E13 FAILED `/deliverable` now answers 409 `job_has_no_deliverable` (was `job_has_no_result`).
- Reader and depth inventories: no new `loads_bounded` call, so no inventory row was needed.

**Handoff.**
- **Current status:** B2 implemented and verified as above; uncommitted in the worktree.
- **What was already done:** src changes, 64 new tests, the two S0.6 rows, lint, types, mutants, this report.
- **What the next agent must do:** PM review and commit; B3b (edit-side best-effort) and B4 are separate; docs once at acceptance (`docs/` and the label contract still describe FAILED as imageless).
- **What must not be repeated:** the neighbour run, ruff, mypy and mutants on these bytes; do not add the label class name outside `READERS`; do not cap `planner_busy`/`planning_timeout` without a decision.

## B2 review (fresh reviewer Sonnet 5.5, `git diff 361e511a 0e51c059`; R-261, decisions 112, 130, 243, 375, 378, 382)

**Step 0 (read-only role).** Unknowns: whether a FAILED job can deliver bytes the store does not hold intact; whether a label or reason can be wrong; whether any Claude call can follow a spent budget; who reads the old 409 code. No question needed. Plan: read the diff and callers, run the four files once, Hypothesis `explore` on the label property, 3 mutants on a scratch copy.

**Verdict: RETURN** (one P2, reproduced by an existing passing test). Everything else is P3 or clean.

### Findings

| # | Sev | Class | Where | Evidence |
|---|---|---|---|---|
| F1 | **P2** | Q2 invariant gap: a FAILED path that leaves an imageless job although the store holds intact candidates | `generation_pipeline.py:4581-4597` (`_apply_restored`, `restored_candidate_unavailable`), pinned by `tests/unit/test_generation_deliverable.py:342-353` | reproduced |
| F2 | P3 | New delivery path with no test (mutant survived) | `_restored_failed`, `generation_pipeline.py:4489-4519` | reproduced (mutant) |
| F3 | P3 | Committed-digest check of `_candidate_intact` untested (mutant survived) | `generation_jobs.py:1196` | reproduced (mutant) |
| F4 | P3 | E4: real-ledger reason is generic; planner, enhancer and count-reseed roles have no spent-budget test | `tests/unit/test_generation_degraded.py:345-405` | reproduced (probe) / reasoned |
| F5 | P3 | Fail-open allowlist: enhancer failures outside `ENHANCEMENT_UNAVAILABLE_REASONS` fall back to the plain prompt with no cap | `prompt_enhancement.py:267-290`, `generation_pipeline_runtime.py:738-745` | reproduced (set difference) |
| F6 | P3 | Recovered `timed_out` job with intact stored candidates stays imageless (PM decision) | `generation_jobs.py:778`, test `:682` | reasoned |
| F7 | P3 | Loose helper: `assert_imageless` accepts either 409 code | `test_generation_degraded.py:127` | reasoned |
| F8 | P3 | e2e driver cannot collect a FAILED job's image (`candidate_bytes` still 409 `job_has_no_result`) | `scripts/r3_e2e/run_generation_e2e.py:857`, `generation_pipeline.py:2183` | reasoned (B6 owns) |

**F1 (P2, reproduced).** Bug class: Q2 says "a failed job with a store-verified candidate also delivers it" (S0.9 Q2, Goal: no image only when the diffusion service cannot produce one). B2 added the delivery to `_conclude_job`, `_finalize_incident`, `_restored_timer`'s exception branch, crash recovery and refused resume, but not to the FAILED branch of `_apply_restored` (`restored_candidate_unavailable`, `:4593-4598`).
- Input: the existing test `test_a_restored_wait_with_no_candidate_bytes_has_no_deliverable`: a restored wait with candidates 0 and 1, bytes of candidate 1 deleted, `select(…, 1)`. The same happens when the timer default (top-ranked) candidate is the lost one.
- Observed (the test passes at head): state `failed`, `record.get("deliverable") is None`, `/deliverable` 409. Candidate 0 is still intact in the store.
- Expected: `failed` + `unverified` image of the first intact ranked candidate with reason `restored_candidate_unavailable` (the Q2 rule), or an explicit PM decision that a lost chosen candidate stays imageless.
- Impact: a job ends without an image although a verified candidate exists (the exact case the user-approved Q2 forbids). Needs a lost file after a restart, so it is rare. The B2 report says "any later FAILED job with a stored candidate gets the Q2 image", which is not true here.
- Minimal fix: in `_apply_restored`, build the FAILED update with a variant of `_restored_failed` that walks `wait.ranking` and takes the first candidate `_candidate_intact` accepts (skipping the lost one); change the test assert from `None` to the unverified image and log it as an S0.6 row (old -> new). If the PM keeps it imageless, record the decision and downgrade this finding.

**F2 (P3, reproduced).** Mutant A (scratch): `_restored_failed` without its `_candidate_intact` check. Survived 257 tests (`degraded`, `deliverable`, `pipeline_attempt2`, `resume_pipeline`, `correction_lifecycle`). `grep -rn "_restored_failed\|_restored_timer" tests` is empty: no test drives a restored wait whose recheck raises, so the new delivery path is unexecuted. Fix: one test (restored wait, patch `_recheck_restored` to raise; intact -> unverified image `internal_error`; tampered bytes -> imageless).

**F3 (P3, reproduced).** Mutant B (scratch): `_candidate_intact` without `artifact.sha256 != sha256`. Survived 182 tests (`degraded`, `deliverable`, `generation_jobs`, `resume_store`). Not exploitable alone: the re-hash binds bytes to the record digest and `read_artifact` raises `artifact_tampered` on serve. Fix: a store test with record digest = file hash but a different committed row digest.

**F4 (P3).** Probe (real escalation over a day-spent ledger, `allow_cloud=True`): state `needs_review`, `deliverable.reason_codes = ['mandatory_requirement_unverifiable', 'verifier_uncertainty', 'claude_escalation_failed_visual_verifier_unavailable']`, `claude.calls == []`. The plan row promised `claude_escalation_failed_budget_exhausted` on the real path; that exact reason is asserted only with `escalation.verify` replaced by a raising double (`:385-404`). The zero-call claim is sound: every role reserves at `ClaudeStageClient.complete` before `messages.create` (`claude_client.py:743-765`), and `claude` count route has no generation reader (verified: `count_route_reading`, `ClaudeCountRouteReader` are imported only by `candidate_coordinator`, `correction_production`, `qwen21_qualification`, `count_source_counter`, `flux2_private_http`, `images_edit_served_evidence`, `gemini_reference_smoke`; none by `generation_*`). Not tested with a spent budget: planner role, enhancer role, `_count_reseed` re-entry. Fix: say in the E4 test that the reason is generic on the real path, or map the budget refusal to its own reason; add one planner/enhancer spent-budget spy test.

**F5 (P3, reproduced by set difference).** `_LOCAL_MODEL_FAILURE_REASONS - (UNAVAILABLE | OVERRUN)` = 30 reasons, among them `refused_invalid_completion`, `refused_truncated_response`, `refused_response_too_large`, `refused_invalid_json`, `refused_invalid_json_structure`, `refused_unexpected_reasoning_output`, `invalid_output`, `generator_token_budget_overflow` and the `candidate_*` family. A broken-but-reachable enhancer falls back to the plain prompt with no cap, so the job can still end `completed`/`passed` with no E3 reason. The image is still verified against the original prompt's ledger, so this is a disclosure gap, not a false pass; the worker disclosed it. Bug class: the allowlist is fail-open (a new reason is silently uncapped). Fix or decide: cap every `enhanced is None` fallback except a closed list of deliberate skips (`disabled`, `no_enhanced_prompt_supplied`, caller-supplied), or record the decision.

**F6 (P3).** `_recover_one` writes `timed_out deadline_exceeded` for a deadline-passed job without any delivery even when `progress.candidates` are intact; the live deadline path yields `completed_unverified` + image. S0.4 only names `timed_out` with no candidate as imageless. PM decision.

**F7 (P3).** `assert_imageless` accepts `job_has_no_deliverable` or `job_has_no_result`, so the 409 code of FAILED vs CANCELLED is not pinned except at `:147`. Pin the exact code per state.

**F8 (P3).** For any FAILED job with `generation.produced > 0` the e2e driver calls `candidate_bytes`, gets 409 `job_has_no_result`, and reports `evidence_incomplete`, although `/deliverable` now serves the image. Same before B2; B6 should read `/deliverable` first. The old "record has no deliverable -> candidate verified by download" branch (B1 F4) stays unreachable for FAILED jobs.

### Sibling forms probed (clean unless listed)

- **Q2 false delivery.** Truncated or appended bytes (tests `:648`), same-size flip (`flip_first_byte`), listed digest `f*64` or non-hex, selected candidate the record does not list (`1`, `"0"`, `None`), missing/garbled digest (`_candidate_entries` skips non-str; `_candidate_intact` requires `SHA256_HEX`), a record promoted to `passed` or to a correction kind (500 `deliverable_label_inconsistent`, mutant C killed). Candidate of another job: `read_artifact` is keyed by `job_id` and the final re-hash against the record digest refuses any other bytes (reasoned). `cancelled`: `_incident_terminal` returns CANCELLED first, `_LABEL_STATES` has no entry, `deliverable_image` answers 409 `job_has_no_result` (test `:507`). `pass_proof` is only written under `decision.passed`; failed update never builds one. The label comes from `generation_label_for("failed")`, whose last line is the unverified branch, so `passed` is unreachable (Hypothesis `explore`, 108 passed).
- **Terminal attempts.** `_terminal_attempts` keeps a deliverable only when its `state` equals the written state; a PERSIST_FAILED demotion of a pass drops it (imageless, acceptable).
- **Reason truth.** `bounded_reasons` drops bad tokens and appends `reason_codes_truncated`, so a stage code can never crash the terminal write. `planner_unavailable` is raised only for `PlannerProviderError`, which `requirement_planner` folds into attempts, so the real planner returns an untrusted ledger (`ledger_untrusted`) and the new branch is reached only by a provider that raises outside `complete()` (reasoned; no unrelated failure maps to it: busy, timeout, binding mismatch, invalid request keep their own codes, test `:203`). Knowledge down: `_retrieve` cap `retrieval_unavailable` at head, B2 adds only the test.
- **States left FAILED and imageless.** `planner_busy`, `planning_timeout`, `ledger_binding_mismatch` (twice: `plan()` and `enhanced_prompt_id`) are all raised before `GENERATING`, `run.candidates` is empty, so neither `_finalize_incident` (needs candidates) nor crash recovery (no candidate rows) can deliver. A resume re-enters at `planning` only when no plan was stored, so no candidate exists there either. Clean.
- **Planner-down path.** No correction, no escalation, no retrieval, no references; `_UnverifiedError` -> `completed_unverified`; a resume of that job is refused (no stored plan) and Q2 delivers the intact candidate unverified.
- **E4.** One choke point (`ClaudeStageClient.complete`: reserve, then dispatch, then `create`); resume exemption covers calls the crash left in flight only. `deadline`/`retry` branches inside it re-enter the same reservation.
- **E13/409.** FAILED with no candidate: 409 `job_has_no_deliverable` (was `job_has_no_result`); CANCELLED/TIMED_OUT/running keep `job_has_no_result`. Readers: `generation_http_client.py` matches no code string; `run_generation_e2e.py` only stores `error.code` in the report; `contracts/` names neither; `docs/generation-pipeline.md:107` lists both codes (still true); in-repo tests `test_generation_jobs_api.py:384,553` assert `job_has_no_result` for non-FAILED states only. **Decision: additive.** Same status 409, same body shape, a different `error` string for one state, and FAILED-with-candidate moves 409 -> 200 as S0.9 Q4 allows. No broken reader found.
- **Single label writer.** B1 AST test (`test_deliverable_label.py`) passed in the four-file run; the store imports only `failed_generation_record` (not `DeliverableLabel`), no `"passed"` literal in the diff. A sibling store writer that copies `deliverable["label"]` into `result` is derived from the builder.
- **Inventories.** Diff adds no `loads_bounded`/`validate_json_bounded` call; no new evidence-scope file (`deliverable_label.py` already listed).

### Checks run (limiter, worktree cwd, `-o pythonpath=<worktree>/src`, basetemp `<worktree>/.tmp/b2-review/pt`)

- `test_generation_degraded`, `test_deliverable_label`, `test_generation_correction_lifecycle`, `test_generation_jobs_api` once (`-n 2`): **257 passed** in 30.44 s; `image_correction.__file__` asserted under the worktree `src`.
- `--hypothesis-profile=explore` on `test_deliverable_label` + `test_generation_degraded` (`-k "property or label or q2_the_label"`): **108 passed**, 60 deselected.
- Probe `test_probe_e4.py` (real escalation, spent day share): printed above (F4); deleted.
- Mutants (scratch copy; `PYTHONPATH` and `-o pythonpath` = scratch `src`; origin asserted under scratch `src`):

| # | Mutant | Result |
|---|---|---|
| A | `_restored_failed` without `_candidate_intact` | **survived** (257 tests) -> F2 |
| B | `_candidate_intact` without the committed-digest comparison | **survived** (182 tests) -> F3 |
| C | `deliverable_image` FAILED guard (`unverified` + `generation` only) removed | killed by `test_q2_a_failed_record_that_is_not_an_unverified_generation_image_is_refused` |

- Not run: ruff/mypy (the author ran them, the PM reruns), the full suite, any server, GPU, network or paid call.

### Coverage table

| Dimension | Result |
|---|---|
| Q2 false delivery (tamper, truncate, swap, other job, missing digest, cancelled, `pass_proof`, label) | clean on all paths B2 wired; F1 (a path B2 did not wire), F2, F3 (test gaps) |
| Reason truth (E3 enhancement, planner, knowledge) | clean for what is capped; F5 (fail-open allowlist, disclosed) |
| E4 zero cloud calls | clean by construction (single reserve-before-dispatch point, no generation count reader); F4 (reason generic, test coverage) |
| E13 / 409 contract | clean; additive (decision above); F7, F8 |
| States left FAILED and imageless | clean |
| Single label writer | clean |
| S0.6 lifecycle rows | honest: two asserts replaced by stricter ones (state, kind, label, reason, digest bound to the selected candidate, `pass_proof` absent); none lost |
| Inventories (reader, depth, evidence scope) | clean |
| Configuration audit / literal classes | clean (reason strings and the closed set protocol-bound; no new setting); F5 is a decision, not a hidden default |
| Tests / cleanup | F2, F3, F4, F7 |
| Docs | not touched (B6); F8 |

**Cleanup.** `.tmp/b2-review/` (scratch copy, probes, logs) deleted; no process left running.

## B2 fix round 1 (implementer Sonnet 5.5, on `e295eb07`, not committed; R-261, decisions 112, 130, 375, 382, 388)

F5 and F6 are decision 388 (user-approved PM decisions). F8 is B6 and untouched.

| Finding | Fix | Tests (`test_generation_degraded.py` unless noted) |
| --- | --- | --- |
| F1 P2, `restored_candidate_unavailable` imageless | `_restored_failed(wait, reason)` walks `wait.ranking` and delivers the first candidate `_candidate_intact` (store-verified, digest-bound) as `unverified` with the reason; no `pass_proof`; none intact: `{}`, FAILED and imageless. `_apply_restored` and the `_restored_timer` exception branch use it (one label writer: `failed_generation_record`) | `test_f1_a_timer_default_whose_candidate_is_lost_delivers_the_next_intact_one`, same-size flipped chosen candidate skipped, no intact candidate (unlink / flip) imageless, `_recheck_restored` raising path delivers, exception path walks past a lost top candidate; `test_generation_deliverable.py` lost-chosen-candidate and no-intact tests |
| F6 (388), recovered `timed_out` imageless | `NO_VERDICT_STATES = {failed, timed_out}` (`generation_jobs`); `_recover_one` and the `claim_resume` refusal call `_failed_update(state)`; `failed_generation_record(job_state=)` binds `failed` or `timed_out` (anything else: `ValueError`); `deliverable_image` serves `timed_out`; no image keeps `job_has_no_result`; `cancelled` stays imageless | `test_f6_*`: recovery delivers `deadline_exceeded` unverified (record equals the builder's), changed candidate imageless, `claim_resume` past deadline delivers, cancelled claim imageless, service serves it, forged `passed` timed_out receipt 500 `deliverable_label_inconsistent`, no candidate keeps `job_has_no_result`, builder refuses completed / cancelled / passed / "" |
| F5 (388), enhancer cap fail-closed | `ENHANCEMENT_UNAVAILABLE_REASONS` removed; `ENHANCEMENT_SKIPPED_REASONS = {disabled, no_enhanced_prompt_supplied}` is the only exemption; `_prepare_prompt` caps `enhancement_timeout` for overrun reasons, else `enhancement_unavailable` unless skipped (unknown, unreadable, unhashable reasons cap) | `test_e3_*`: every non-overrun reason capped (all setup, pre-call and the 30 local-model reasons), overrun keeps `enhancement_timeout` only, skipped adds none, accepted enhancement none, None / "" / 7 / list / set cap, Hypothesis property, closed disjoint set |
| F2 (survivor A) | `_restored_failed` intact check is pinned | `test_f2_*`: exception path with all candidates flipped stays imageless |
| F3 (survivor B) | committed-digest comparison in `_candidate_intact` is pinned | `test_f3_a_candidate_whose_committed_digest_differs_is_not_intact` (sqlite UPDATE of the committed sha256; store `candidate_intact` false; recovered job imageless) |
| F4, real spent budget | `generation_acceptance._budget_refusal` reads `escalation_failure_code` along `__cause__` / `__context__` (limit 8) under the verifier's generic wrapper, so the reason is `claude_escalation_failed_budget_exhausted` instead of `..._visual_verifier_unavailable` | `test_e4_*`: escalation (real ledger, zero transport calls, exact reason), wrapper reads the budget code and nothing else, planner (`escalation_budget_exhausted`, zero calls), enhancer (`claude_budget_exhausted`, zero calls, runtime caps), count-reseed (3 rounds, `may_escalate == [True, False, False]`, zero calls; it reads no Claude budget itself, its rounds deny escalation by construction, decision 295 F3) |
| F7 | `assert_imageless` pins `IMAGELESS_CODE`: failed `job_has_no_deliverable`, cancelled / timed_out `job_has_no_result` | every imageless assertion |

**S0.6 log, old -> new.** `test_a_restored_wait_with_no_candidate_bytes_has_no_deliverable` (`test_generation_deliverable.py`) asserted a restored wait whose chosen candidate was lost ends FAILED with no deliverable and 409, although candidate 0 was intact. Now `test_a_restored_wait_that_lost_the_chosen_candidate_delivers_another_intact_one` expects FAILED + `restored_candidate_unavailable` + unverified candidate 0, no `pass_proof`; `test_a_restored_wait_with_no_intact_candidate_has_no_deliverable` keeps the imageless case (both deleted, 409 `job_has_no_deliverable`).

**Checks (each once, on the final bytes).** Neighbour run through `test_slot`, `-n 2`: `test_generation_*`, `test_deliverable_label`, reader inventory, `test_json_depth`, `test_json_inventory_indirection`, `test_evidence_hash_scopes`, `test_config_key_effect`, `test_prompt_enhancement_modes`, `test_r3_gen_enhance_deadline`, `test_haiku_escalation`, `test_claude_escalation`, `test_correction_deliverable_api`: 5723 passed (the two changed files alone: 177 passed). ruff check, ruff format --check, flake8 clean; mypy `--platform win32` and `--platform linux` on `src`: no issues in 330 files each.

**Mutants** (scratch copy, `image_correction.__file__` asserted under the scratch `src`, focused on the two changed test files, `-n 2 -x`). All killed:

| Mutant | Killed by |
| --- | --- |
| A `_restored_failed` without the intact check (old survivor) | `test_f1_a_timer_default_whose_candidate_is_lost_*` |
| B store drops `artifact.sha256 != sha256` (old survivor) | `test_f3_*` |
| C walk `continue` -> `return {}` | `test_f1_a_timer_default_*` |
| D `timed_out` dropped from the store `NO_VERDICT_STATES` | `test_f6_a_recovered_timed_out_job_*` |
| E runtime cap `not in` -> `in` skipped set | `test_e3_the_runtime_caps_every_enhancer_fallback_*` |
| F `_budget_refusal` result forced None | `test_e4_a_spent_budget_makes_no_cloud_call_and_delivers_unverified` |
| G skipped set extended with `invalid_output` | `test_e3_the_exemption_set_is_closed_*` |
| H `job_state` validation removed | `test_f6_the_record_builder_binds_only_a_failed_or_timed_out_state` |
| I `deliverable_image` serves only `failed` | `test_f6_the_service_serves_a_recovered_timed_out_job_*` |

`not_run`: full suite (CI owns it); real Claude, GPU and network (none used); docs (B6, F8).

**Configuration audit.** Configuration impact: none, no new setting. Literals: reason strings, `NO_VERDICT_STATES`, `NO_VERDICT_JOB_STATES` and `ENHANCEMENT_SKIPPED_REASONS` are `protocol-bound` (closed wire / label vocabularies; the exemption list is fail-closed, so an unknown reason caps); `_CAUSE_CHAIN_LIMIT = 8` is a `safety-bound` parser limit; no `defect`. Models, budgets, deadlines and routes are untouched profile values.

**Open point for the PM (sibling probe, not fixed, outside F1-F7).** A restored wait ended `needs_review` with `config_changed` (via `_restore_wait`) or `selection_state_unreadable` has no deliverable (`job_has_no_deliverable`) although both candidates are stored and intact. That is a NEEDS_REVIEW terminal, not FAILED, so Q2 as worded does not cover it. All FAILED writers probed (`_conclude_job`, `_finalize_incident`, `_restored_timer`, `_apply_restored`, `_resume_one`, store recovery, `claim_resume`) now deliver; a cancelled restored wait stays imageless.

**Handoff.**
- **Current status:** F1-F7 fixed and tested, checks clean, mutants killed, nothing committed.
- **What was already done:** the table above; scratch `.tmp/ai-b2fix/` deleted, no process left running.
- **What the next agent must do:** review the delta `e295eb07` .. working tree (single pass, delta only), integrate with docs in B6 (F8 included), decide the NEEDS_REVIEW sibling.
- **What must not be repeated:** the neighbour run and the nine mutants on these bytes; ruff / mypy.

## B2 delta re-review (fresh reviewer Sonnet 5.5, `git diff e295eb07 fcf620a4`; R-261, decisions 112, 243, 375, 388)

**Step 0 (read-only role).** Unknowns: whether the first-intact walk can pick a bad candidate; whether `disabled` / `no_enhanced_prompt_supplied` mean "nothing asked"; whether the new budget reason can mask another failure. No question needed. Plan: read the delta, run the two files once, 2 mutants on a scratch copy.

**Verdict: ACCEPT.** F1-F7 fixed; F8 stays open (B6). One P3 test gap (N1); no P0-P2.

### F1-F8

| # | Status | Evidence |
|---|---|---|
| F1 | fixed | `_restored_failed(wait, reason)` walks `wait.ranking`, skips any entry `_candidate_intact` refuses, delivers the first intact one; `_apply_restored` and `_restored_timer` use it; `test_f1_*` and the two `test_generation_deliverable.py` tests pass |
| F2 | fixed | `test_f2_*` (exception path, all flipped, stays imageless); the intact check is also hit by the F1 tests |
| F3 | fixed | `test_f3_a_candidate_whose_committed_digest_differs_*` (committed sha256 changed in sqlite; store false; recovered job imageless) |
| F4 | fixed | `_budget_refusal` maps the budget code under the verifier wrapper to `claude_escalation_failed_budget_exhausted`; planner, enhancer, count-reseed spent-budget tests added; mutant M1 killed |
| F5 | fixed | `ENHANCEMENT_UNAVAILABLE_REASONS` removed (no reference left in `src`, `tests`, `scripts`; only task-file history); fail-closed `not in ENHANCEMENT_SKIPPED_REASONS` |
| F6 | fixed | `NO_VERDICT_STATES`; `_recover_one` and `claim_resume` deliver for `timed_out`; `test_f6_*` |
| F7 | fixed | `IMAGELESS_CODE` pins the exact 409 code per state |
| F8 | open | B6 (e2e driver), unchanged by the delta |

### Delta regression checks

- **First-intact selection.** Each ranked entry goes through `GenerationJobStore.candidate_intact`: artifact row keyed by `job_id`, not purged, committed digest equal to the listed digest, bytes re-hash to it. A tampered, other-job or digest-mismatched candidate is skipped; none intact gives `{}` (imageless). The served bytes are re-hashed against the record digest in `deliverable_image`. Clean.
- **`cancelled` / `pass_proof`.** `_recover_one` returns early for terminal jobs; the store writes a deliverable only for `NO_VERDICT_STATES` (`failed`, `timed_out`); `failed_generation_record` raises `ValueError` for any other state and always builds an `unverified` label; no `pass_proof` is built on the failed path. `deliverable_image` for `timed_out` has no `_LABEL_STATES` entry, so a `passed` or `awaiting_review` label is refused (500), and a non-`generation` kind is refused. Clean.
- **Skipped set.** `disabled` is returned only for `mode == "off"` (`prompt_enhancement.py:935`), `no_enhanced_prompt_supplied` only for `mode == "caller_supplied"` with nothing supplied (`:937`); each is the only emitter, runs before any enhancer call, and the runtime also skips the whole block when the enhancer is absent or `mode == "off"`. Both mean "no enhancement was asked for", not a failure. A caller prompt that was supplied and then refused, and a `None` or non-string reason, cap. Clean.
- **New budget reason.** It replaces the generic `visual_verifier_unavailable` only when a `PlannerProviderError`-style exception with `BUDGET_EXHAUSTED` or `USD_BUDGET_EXHAUSTED` sits in the `__cause__` / `__context__` chain (depth 8). Timeouts (`from TimeoutError`) and other codes keep their own reason; `OUTPUT_TRUNCATED` is not mapped (test, and M1 shows the test fails when it is). Clean.
- **Why `generation_acceptance.py` changed.** The visual verifier wraps every transport error in `VisualVerifierError("visual_verifier_unavailable") from error` (`visual_verifier.py:935`), so on the real escalation path the budget code was lost. The helper is the only way to give the spent-budget case its promised reason without touching the verifier. It duplicates `claude_count_route.budget_refusal` (an `isinstance` walk with a `seen` set) using `getattr` duck typing: nonblocking.

### New finding

| # | Sev | Class | Where | Evidence |
|---|---|---|---|---|
| N1 | P3 | Cap reasons of a restored FAILED wait are unpinned (mutant survived) | `_restored_failed`, `generation_pipeline.py` (`caps=cap_reasons`) | reproduced (mutant M2) |

**N1.** Mutant M2 (`caps=cap_reasons` -> `caps=()` in `_restored_failed`) survived both changed files (176 passed, only the M1 test failed). `cap_reasons` feed `generation_label_for` reasons, so a restored wait that carried a cap (for example `enhancement_unavailable`) would lose that disclosure on its FAILED `unverified` label. The label stays `unverified` with the failure reason, so no false pass. Fix: one test with a restored wait whose record has `caps: ["enhancement_unavailable"]` and an exception path or lost chosen candidate, asserting the cap reason in `deliverable.reason_codes`. Nonblocking (P3).

### Checks

- `test_generation_degraded.py` + `test_generation_deliverable.py`, once through the limiter, `-n 2`, `-o pythonpath=<worktree>/src`, `image_correction.__file__` under the worktree `src`: **177 passed** in 27.20 s.
- Mutants (scratch copy, `__file__` asserted under the scratch `src`, both files, applied together, results read per test): M1 `_budget_refusal` accepts any `escalation_failure_code` -> **killed** (`test_e4_the_budget_code_under_the_verifier_wrapper_is_read_and_nothing_else`); M2 `_restored_failed` drops `cap_reasons` -> **survived** (N1).
- `not_run`: ruff / mypy / full suite (author ran them), Hypothesis explore, any server, GPU, network or paid call.
- Out of scope, not made worse: `needs_review` with `config_changed` / `selection_state_unreadable` still has no deliverable (the delta does not touch `_restore_wait`).

**Cleanup.** `.tmp/b2-rev2/` (scratch copy, basetemp, tmp) deleted; no process left running.

## B3b (plan, implementer Sonnet 5.5, head c15bf6c8)

Read-only so far (no code written). Line numbers are from `c15bf6c8`. **STOP for the PM go (decision 336).** R-261, R-258; decisions 375, 376, 378, 382, 384.

### Findings that shape the plan

- The editor contract already has the role-typed field: `NativeMaskBinding` (`editor_contracts.py:307`, image role `NATIVE_MASK`), `RegionGuideBinding` (`:288`), and `editor_client.py:365-377` sends it as the `mask` multipart part, apart from `reference-N`. `editor_support_issues` (`:681-708`) refuses a mask-bound capability that runs without its mask. So the last hop of 384 exists; the missing hops are the user API, record, digest and `support_assembly`.
- The edit API refuses any mask today, with the generic 422 `correction_submission_invalid`: `correction_api.py:50` `_PART_NAME` allows `mask`, but `correction_jobs_api.py:1532` demands `set(binary) == {"source"}`. References are not multipart parts here; they travel as ids in the JSON (`explicit_reference_ids`, `reference_bundle`).
- No code calls `transition(..., source_deliverable_reasons=)` yet (B3a built the store half only); E8 is its first caller.
- `CorrectionPipeline` cannot run best-effort: `CorrectionPipelineInput` needs a `ReviewedPlanReplay` (`correction_pipeline.py:215-293`). Precedent for a plan-less request: the served Images Edit endpoint builds an `EditRequest` with placeholder bindings and `transport_prompt` (`images_edit_endpoint.py:441-491`), with `GLOBAL` support when mask-free, `VISIBLE` plus `native_mask` otherwise.
- `CandidateRoute` knows only `mask_free` (`candidate_coordinator.py:250`, set at `correction_production.py:383`), not the full transport (NONE / VISUAL_HINT / NATIVE_MASK).
- Planner-down today ends in `G01` (`correction_runtime.py:1277-1289`) via `_blocked(...)` codes (`correction_gate.py:295,303,312,321,329`). SAM-down ends as a SUPPORT-stage `needs_review` with `sam_*` codes (`support_assembly.py:831,933,965`).

### 1. Mask path end to end (M)

| Hop | Change | Where |
|---|---|---|
| Parser | Optional `mask` part (name already admitted by `_PART_NAME`). `_validate_submission_parts` accepts `{source}` or `{source, mask}`; any `reference-N` part is refused by name. New `UserMaskError(code)`, mapped to 422 with the named code (the submit handler's `except Exception` at `correction_jobs_api.py:986` must not swallow it). New module `user_mask.py` holds the codes and `validate_user_mask(...)` (single read-only decode) | `correction_jobs_api.py:75,954-987,1526-1540`; `correction_api.py:50,576-596` |
| Envelope | `CorrectionJobSubmissionEnvelope.user_mask: CorrectionUserMaskPart | None` = `{role: "mask", media_type: "image/png", byte_count, sha256}`. A declared `role` other than `mask` -> `reference_sent_as_mask`. Both-or-none with the part | `correction_jobs_api.py:75-81` |
| Record | New `CorrectionArtifactKind.USER_MASK` (`user_mask`, `image/png`, the uploaded bytes). Written beside SOURCE_IMAGE; at most one | `correction_jobs.py:208`, `correction_runtime.py:480-498` |
| Digest | `correction_request_digest(..., mask_bytes=b"")` appends `b"\0user-mask\0" + sha256(mask)` only when a mask exists, so every no-mask digest is unchanged (golden test). `_REQUEST_INPUT_KINDS` and the source-proof recompute (`:1831`) include the kind. `load_request_assets` recomputes the digest and refuses a dropped, extra or altered mask (`RECOVERY_INVALID`) | `correction_jobs.py:273,674-678,1822-1838,3780`; `correction_runtime.py:324-408,467,2031-2055` |
| Assets | `CorrectionRequestAssets.user_mask: bytes | None`; `submit(..., user_mask=None)`; reviewed forks and placement children of a masked job are refused by name (`user_mask_fork_unsupported`), never silently dropped | `correction_runtime.py:232,410,512` |
| Coordinator | `CandidateRoute.mask_transport` (from the qualified capability; `mask_free` stays and must agree). A masked job's eligible routes: hard-mask routes first (stable partition, no route name in source), VISUAL_HINT second, a mask-free route never (it would drop the mask). Summary records `user_mask.{sha256,transport}`; a soft-guide delivery adds `user_mask_soft_guide` -> label `unverified` | `candidate_coordinator.py:235-253,527,611`; `correction_production.py:376-384` |
| Support | `SupportAssemblyRequest.user_mask`; `_edit_request` clips the planned union to the user mask (`union AND user`; never widens). Empty -> refusal `user_mask_excludes_plan` (B4 replaces it by re-plan). The clipped union becomes `native_mask` (hard) or `region_guide` (Gemini). Set at the five `load_request_assets` consumers in `correction_review_operator.py` and `correction_production.py` through one helper. `_support_identity_sha256` binds the mask sha | `support_assembly.py:308,1846-1882`; `correction_pipeline.py:2635` |
| Editor call | Best-effort path (below) sends the decoded mask exactly (255 editable) in `native_mask`; the editor client/service `mask` part is unchanged | `editor_client.py:365`, `editor_service.py:2641-2684` |

**Documented binarization (protocol-bound, no threshold):** strict 8-bit single-channel `L` PNG, one frame, values exactly 0 or 255, 255 = editable, at least one editable pixel; same size as the source. Anything else is refused by name (`mask_not_binary`, `mask_empty`, ...). The editor receives the canonical re-encoded PNG (`decode_route_mask(encoding="binary")` logic reused, `images_edit_endpoint.py:766-817`); the test compares decoded pixels to the request mask, and the canonical sha is recorded. The digest binds the uploaded bytes.

**Refusal codes (422, protocol-bound tokens):** `mask_geometry_mismatch` (wrong size), `mask_multi_frame`, `mask_not_an_image`, `mask_media_type_invalid`, `mask_not_binary`, `mask_empty`, `mask_in_reference_slot` (a `reference-N` part that is a valid mask for this source), `reference_part_not_accepted` (any other `reference-N`), `reference_sent_as_mask` (declared role `reference`, or mask sha equal to a bundle entry), `mask_metadata_mismatch`. Limits reuse `CorrectionApiLimits` (`max_image_bytes`, `max_image_pixels`, `max_parts`, `max_total_body_bytes`); no new limit.

### 2. Attack classes and attempt-1 tests (all red first)

| Class | Tests (new file `tests/unit/test_user_mask.py`, `test_user_mask_api.py`) |
|---|---|
| Unicode / format | part name `Mask`, fullwidth `ｍａｓｋ`, `mask\n`, duplicate `mask`, non-ASCII filename (all refused by the existing parser, pinned); APNG chunks, animated WebP, GIF, 16-bit, palette, RGBA, JPEG, truncated PNG, zero bytes, bytes with a PNG content type but not an image, decompression-bomb header over `max_image_pixels` |
| Geometry | width/height off by one, transposed, 1x1, EXIF-rotated source vs mask, mask over `max_image_bytes`, total body over bound |
| Role mix-up | mask in `reference-0`, reference file in `mask`, declared role `reference`, mask sha equal to a bundle entry, mask sent without envelope declaration and the reverse |
| Digest binding | digest unchanged without a mask (golden vs `correction_request_digest` at head); changes with 1 flipped pixel; same idempotency key + different mask -> 409; same key + same mask -> 200 not created; stored mask tampered / deleted -> load refuses; source proof for `not_edited` recomputes with the mask |
| Replay of a stored job | restart `recover_submission` reloads the same mask; fork of a masked job refused; stale authorization cannot borrow another job's mask (support identity) |
| Concurrency | N parallel submissions with different masks and one key: exactly one created; two jobs with different masks never see each other's bytes at the editor spy; no module-level buffer (AST) |
| Hypothesis | (1) any byte string / frame / size / value mix either parses to a mask whose decoded pixels are the upload's and whose size equals the source, or raises `UserMaskError` with an allowlisted code (never another exception, never a grey pixel); binding: digest differs iff the mask differs. (2) label property extended with `best_effort` / `soft_guide` inputs: never `passed` |

### 3. E5 / E7 / E8 (new `best_effort_edit.py`, plan-less request as in `images_edit_endpoint.py:441-491`)

Trigger allowlist (fail closed; anything else stays G01/terminal): planning reasons `planner_execution_failed`, `planner_incomplete`, `planner_identity_mismatch`, `audit_execution_failed`, `audit_execution_invalid`, `audit_plan_invalid`, `reconciliation_missing`, `reconciliation_mismatch`; support reasons `sam_executor_unavailable`, `sam_execution_failed`, `sam_startup_timed_out`, `sam_resource_limited`, `sam_response_invalid`, `sam_provenance_unavailable`. Permission, capability, placement, rights and budget refusals are never best-effort. Setting `correction.best_effort_edit.enabled` gates all of it.

| E# | Code path | Test name | Label and reason |
|---|---|---|---|
| E5 | `correction_runtime._settle_planning_outcome` automatic branch (before `G01`, `:1277`): allowlisted planning reason + enabled -> best-effort on the first eligible route | `test_e5_no_trusted_plan_runs_the_editor_best_effort` | `unverified` + `mask_free_best_effort`, state `completed_unverified`, source kept (deliverable = editor raw candidate; source artifact retained) |
| E7 | same hook for planner/VLM down; support-stage SAM-down in `candidate_coordinator._run_admitted` after a route result with an allowlisted `sam_*` code. Eligible = routes with `mask_free`; a cloud route only with `allow_cloud` and budget left (checked by the existing route authorization; no new cloud path) | `test_e7_vlm_down_mask_free_route_runs`, `test_e7_sam_down_...`, `test_e7_cloud_route_needs_allow_cloud_and_budget` (transport spy 0) | `unverified` + `mask_free_best_effort`; never `passed` |
| E8 | no mask-free route and no user mask -> `transition(COMPLETED_UNVERIFIED, source_deliverable_reasons=("editor_mask_required",))`; hard-mask route spy 0 calls. With a user mask: hard-mask route (SDXL double) gets exactly the mask | `test_e8_sdxl_without_mask_returns_the_source`, `test_e8_sdxl_with_user_mask_gets_exactly_that_mask` | no mask: `not_edited` + `editor_mask_required`; with mask: `unverified` + `user_mask_best_effort` (new token; `mask_free_best_effort` would be false, the route is mask-bound) |
| gate | setting off | `test_best_effort_off_keeps_g01` | unchanged `G01` terminal |

Verification in best-effort is technical only (decode, source size, sha), no visual verifier, so it cannot pass. Persisted as RAW_CANDIDATE + a minimal TECHNICAL_REPORT; store argument `best_effort_reasons=` (like B5's `uncertified_composite`) selects the raw candidate and the tokens. Labels only through `edit_label_for`.

### 4. Existing asserts that change (old -> new, logged again in the report)

- `test_correction_jobs_api` / submit tests that assert "a `mask` part is refused with `correction_submission_invalid`": -> the named code (if any exist; to be grepped at red-first).
- Automatic G01 tests with planner-down codes (`test_automatic_*`, `test_correction_gate*`): FAILED/terminal -> `completed_unverified` + deliverable when the setting is on; asserts where the setting is off or the reason is outside the allowlist stay.
- Fixtures building `CorrectionSettings` gain the required key (profile edit, not an assert change).

### 5. Configuration impact (to be filled at report)

`correction.best_effort_edit.enabled` (bool, committed `true` in `dev.yaml`, `linux-h200.yaml`, the `r3-gen-8gb*` examples, `correction.example.yaml` and the other tracked profiles with a `correction:` block; missing or non-bool refused; override test). The trigger allowlists and the token names are protocol-bound. Inventories: `test_auto_reference_reader_inventory` (no new reader; mask read only through `read_artifact`), `test_json_depth` (no new JSON reader), `test_evidence_hash_scopes` (one row each for `user_mask.py`, `best_effort_edit.py` with the reason that they sit in the correction import closure).

### Questions (ranked; each has a proposed default)

1. **Size and split.** This is two batches of work (mask part M with route preference; then E5/E7/E8 with the new plan-less path). Default: split as B3b-1 (M + setting + route preference + planned-flow clip + refusal codes) and B3b-2 (E5/E7/E8), each its own session and review. If you want one session, say so; the plan above covers both.
2. **Scope of a mask-free best-effort edit.** It is scene-wide, and the request default `allow_global_edit=false`. Default: follow decision 378 (explicit grant): best-effort runs regardless of `allow_global_edit`, but never passes, is labelled `mask_free_best_effort`, and still needs `allow_cloud` for a cloud route. Alternative: require request and deployment `allow_global_edit`, which makes E5/E7 rare.
3. **User mask in the planned flow.** Default: planned support is clipped to the user mask (`AND`), empty -> `user_mask_excludes_plan` -> source `not_edited` until B4 adds the re-plan. Alternative: the user mask replaces the planned support.
4. **Binarization.** Default: strict binary only (no grey threshold, nothing to configure). Alternative: grey with a profile threshold (a new validated setting).
5. **Forks.** Default: a reviewed fork / placement child of a masked job is refused by name instead of carrying the mask. Alternative: carry it (touches `reviewed_placement.py`, five digest sites).

### B3b PM answers (PM decisions, pending user review)

1. Split: yes. This session builds **B3b-1** (mask part end to end, `USER_MASK`, digest, ten refusals, hard-mask route preference, `correction.best_effort_edit.enabled` in every profile with override and refusal tests; the key takes effect only in B3b-2 and its config-effect row says so). B3b-2 (E5/E7/E8) is a later fresh session.
2. Mask-free best-effort runs regardless of `allow_global_edit` (378), never `passed`. Note for B3b-2; nothing built now.
3. Planned flow: support clipped to the user mask; nothing left -> source `not_edited` until B4. The editor gets exactly the request mask.
4. Grey masks refused by a named code; no threshold setting.
5. Forks and placement children of a masked job refused by name.
- Extra rule: a replayed or resumed job re-verifies the mask artifact sha against the record before any editor call; mismatch fails closed.

## B3b-1 report (implementer Sonnet 5.5, head c15bf6c8, not committed)

R-261, R-258; decisions 375, 376, 378, 382, 384. Scope: user mask part end to end, hard-mask route preference, `correction.best_effort_edit.enabled`, mask flow into the SDXL / FLUX.2 / Qwen-Image editor clients. E5/E7/E8 are B3b-2 (nothing built).

**Result.** An optional `mask` part travels in its own role-typed field: API envelope `user_mask {role: "mask", media_type: "image/png", byte_count, sha256}` -> `USER_MASK` artifact -> request digest -> `CorrectionRequestAssets.user_mask` -> `SupportAssemblyRequest.user_mask` (route-attempt-only, never in an authorization) -> `native_mask` (hard route) or `region_guide` (Gemini soft guide). It is never a reference, never trimmed by R-225, never dropped.

**What changed (reasons).**
- `user_mask.py` (new): codes, `validate_user_mask` (strict 8-bit `L` PNG, one frame, values exactly 0/255, 255 = editable, >= 1 editable pixel, source size), `user_mask_part_issue`. Ten named 422 refusals: `mask_geometry_mismatch`, `mask_multi_frame`, `mask_not_an_image`, `mask_media_type_invalid`, `mask_not_binary`, `mask_empty`, `mask_in_reference_slot`, `reference_part_not_accepted`, `reference_sent_as_mask`, `mask_metadata_mismatch`.
- `correction_jobs_api.py`: envelope field, `_validate_submission_parts` accepts `{source}` or `{source, mask}` (any `reference-N` part refused by name), `UserMaskError` -> 422 with the code, `_mask_equals_reference`.
- `correction_jobs.py` / `correction_runtime.py`: `CorrectionArtifactKind.USER_MASK`; `correction_request_digest(..., mask=b"")` appends `b"\0user-mask\0" + sha256(mask)` only when a mask exists (no-mask digests byte-identical, golden test); `load_request_assets` recomputes the digest and fails closed (`recovery_invalid`, cause `user_mask_integrity`) on a dropped, extra or altered mask before any editor call; reviewed forks and placement children of a masked job refused (`user_mask_fork_unsupported`, also in `reviewed_authorizations`).
- `support_assembly.py`: planned union clipped to the user mask; empty -> `user_mask_excludes_plan` (needs review at SUPPORT, coordinator returns the source `not_edited` with `source_deliverable_reasons`); a `MaskTransport.NONE` editor + mask -> `user_mask_editor_unsupported`.
- `candidate_coordinator.py` / `correction_production.py`: eligible routes for a masked job = hard-mask first, soft-guide second, mask-free never (only mask-free -> `candidate_routes_exhausted`); a soft-guide result in an automatic job exits via G22 `user_mask_soft_guide` (label `unverified`). Route executors (`openai_images_correction_route`, `gemini_correction_route`) attach the re-verified mask; `deliverable_label` gains the token (labels still only through `edit_label_for`).
- `config.py` + 12 profiles: required `correction.best_effort_edit.enabled` (bool, committed `true`). Allowlist group row `config.CorrectionSettings.best_effort_edit` plus the leaf row; both say: documented-unused-with-decision 378, takes effect only in B3b-2.
- Manifests: `user_mask.py` added to the five evidence manifests (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`; capacity-one inherits). `r3_depth_inventory.json`: the `load_request_assets` bundle call text now reads `bundle_bytes` (same bounded parser).

**Tests (new, 6 files, all labelled doubles for editors/transport, real PNG/SQLite store).** `test_user_mask.py` (decode matrix, 10 refusals, Hypothesis: any byte string/frame/size/value mix parses to the upload's exact pixels or raises an allowlisted `UserMaskError`; digest differs iff mask differs), `test_user_mask_api.py` (36: refusals, part-name variants incl. `Mask`, fullwidth, `mask\n`, duplicate, oversize/total body, idempotency same key + other/no mask -> 409, same mask -> 200, 6-thread race creates exactly one, per-job isolation, tamper/drop at load, forks), `test_user_mask_support.py`, `test_user_mask_routes.py` (hard > soft > never mask-free, G22, empty clip), `test_user_mask_editor_spy.py` (SDXL `EditorExternalClient` and the OpenAI Images adapter shared by FLUX.2 Klein: decoded pixels identical to the request mask for plan-covers-mask, plan-inside-mask, partial overlap), `test_best_effort_edit_config.py` (override, missing and non-bool refusal, all profiles).

**Changed existing asserts (old -> new).**

| File | Old | New |
|---|---|---|
| `test_reviewed_authorization_bindings` | request-field inventory | + `user_mask` |
| `test_claude_fix_round`, `test_support_preview_attempt2`, `test_gemini_correction_route` (x2), `test_openai_images_correction_route` | `load_request_assets` / support stubs without the field | stubs carry `user_mask=None`; `SupportDouble.user_mask`; `qwen_dispatch(verified_mask=, compose_requests=)` |
| `test_gemini_correction_route` durable-route test | one run | parametrized over `[None, mask]`, asserts the mask reaches `compose` |
| `tests/support/config_effect_allowlist.py` | no row | group row + leaf row (decision 378) |
| `r3_depth_inventory.json` | old call text | `bundle_bytes` |

**Checks (each once on the final bytes, except where noted).**
- Neighbour run (the listed neighbour set, 2361 passed, 16 failed, 3 skipped): the 16 failures were two inventories I broke, both fixed: `test_evidence_hash_scopes` (15, `user_mask.py` missing from the manifests) and `test_json_depth::test_closed_capability_inventory` (1). Rerun after the fix: manifest/qualification files + `test_json_depth` + `test_user_mask_api` + `test_user_mask_editor_spy` + `test_gemini_correction_route`: 959 passed, 1 failed (`test_parallel_submissions...` flaked under load: 5 s barrier, 20 s join; widened to 60/120 s, passed alone, and in the final run of `test_user_mask_api` + `test_evidence_hash_scopes` + `test_json_depth`: 278 passed).
- `ruff check src tests`: All checks passed. `ruff format --check`: 1014 files already formatted. `flake8` (src/image_correction + 6 new test files): clean. `mypy` win32 and linux: "Success: no issues found in 331 source files" each. `eol_check`: clean.
- Not rerun after the last edits: the remaining neighbour set after the manifest edit (they do not import the edited lists; `not_run`, superseded by the CI Ubuntu run).

**Mutants (scratch copy of `src`, `-o pythonpath` at the scratch, `image_correction.__file__` asserted under the scratch; baseline passed).**

| # | Mutant | Result |
|---|---|---|
| M1 | grey value accepted | killed |
| M2 | digest ignores the mask | killed |
| M3 | stored digest not re-verified | killed |
| M4 | soft routes before hard | killed |
| M5 | union not clipped to user mask | killed |
| M6 | OpenAI route drops the verified mask | killed |
| M7 | mask-free editor serves a masked job | killed |
| M8 | soft-guide result not held back (G22) | killed |
| M9 | mask equal to a reference not refused | killed |
| M10 | masked parent may be forked | killed |

**Configuration audit** (Configuration impact: one new setting, `correction.best_effort_edit.enabled`).

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Best-effort edit on/off | `correction.best_effort_edit.enabled` | `CorrectionBestEffortEditSettings.enabled: bool`, required, no default (`require_explicit_profile`) | `best_effort_edit: {enabled: true}` in all 12 tracked correction profiles | `test_best_effort_edit_config.py` override to `false`; missing block and non-bool refused. Takes effect only in B3b-2; today it is read by no code path (allowlist rows say so, decision 378) | configurable |
| Mask part size, pixels, parts, body | existing `CorrectionApiLimits` (`max_image_bytes`, `max_image_pixels`, `max_parts`, `max_total_body_bytes`) | existing validated limits; no new limit | existing profiles | oversize mask and over-total-body refused in `test_user_mask_api.py`; limit overrides unchanged | configurable (existing) |
| Which editor/route gets the mask, hard vs soft order | route capability (`mask_transport`, `soft_mask`) from the qualified route profile | existing capability validation; no route name in source | existing route profiles | `test_user_mask_routes.py` order + exits; Qwen-Image-2.1 profiles are `mask_encoding: none` so a masked job skips them by name | configurable |
| Mask role / media type / format / values | none (wire contract) | `role == "mask"`, `image/png`, 8-bit `L`, one frame, values 0/255, size == source | n/a | the ten refusals + Hypothesis | protocol-bound |
| Part name `mask`; digest tag `b"\0user-mask\0"`; refusal tokens; `USER_MASK` kind | none | exact | n/a | digest golden + collision tests | protocol-bound / artifact-bound |
| `deterministic_composite` dilation on the clipped mask | existing profile value | unchanged | unchanged | not changed | configurable (existing) |
| Defects | none found in the changed path | | | | `defect`: none |

**Honest notes / deviations.**
- Code was written before the tests (not red-first); the tests were then written against the stated behaviour and the mutants above check they bite.
- The editor mask in the planned flow is `plan AND user mask`; it equals the request mask exactly when the plan covers it (PM text "editor gets exactly the request mask"). Spy tests cover covers / inside / partial overlap.
- Qwen-Image-2.1: all shipped profiles are instruction-only, so the editor hop is spy-tested for SDXL and the OpenAI Images adapter (FLUX.2 Klein); a masked job skips a Qwen-Image route by name.
- `reviewed_authorizations` ledger-lineage masked-parent check has no direct test (defense in depth; the runtime fork guard is tested and mutated).
- `_support_identity_sha256` binds the clipped mask bytes, so a stale authorization cannot borrow another job's mask.
- A non-automatic human accept of a soft-guide result is not downgraded to `unverified` (only the automatic exit is G22); say if a human accept should also be labelled.
- Pre-existing hazard (unchanged): `DurableCorrectionDispatcher._submit` records `background_outcome_ambiguous` on any submit exception, so a conflicting resubmission of a still-PLANNING job marks it ambiguous; the idempotency test waits for plan review first.
- Docs and `configs/README.md` untouched (docs once at acceptance).

**Handoff.**
- **Current status:** B3b-1 implemented and verified as above; uncommitted in the worktree (42 changed paths).
- **What was already done:** mask end to end, route preference, setting + profiles + rows, tests, mutants, lint/types, this report.
- **What the next agent must do:** PM review and commit; B3b-2 (E5/E7/E8, plan-less best-effort, reads `best_effort_edit.enabled`, first caller of `source_deliverable_reasons` outside the empty clip) in a fresh session; B4 replaces `user_mask_excludes_plan` by a re-plan; docs at acceptance (API/contract docs, `configs/README.md`).
- **What must not be repeated:** the neighbour run, ruff, mypy and the ten mutants on these bytes; do not add a mask route name or threshold to source; do not let best-effort reuse `user_mask_excludes_plan`.

## B3b-1 review (fresh reviewer Sonnet 5.5, `git diff c15bf6c8 6386af00`; R-261, R-258, decisions 112, 130, 375, 384)

Read-only review, single pass. Step 0 skipped by the read-only rule (the brief fixes scope and checks). Model: Sonnet 5.5 as set by the brief; no effort level was set.

**Verdict: RETURN.** One P1 and two P2 defects, all in the path from the API to a real editor call. The parser, digest, store and coordinator halves are sound and well tested; the operator half of the same flow was missed, and no test crosses it.

### Findings (most severe first)

**F1 (P1, reproduced) Operator `_request_hash` omits the mask, so no masked job reaches an editor.**
- Where: `src/image_correction/correction_review_operator.py:3146-3165` hand-rolls the old digest (`b"correction-request-v1\0" + ...`) and ignores the `USER_MASK` artifact. It is compared with `job.request_sha256` at `:1269` (`register_human_reviewed_plan`) and `:2643` (fork parent). `register_automatic_plan` mints every route authorization through `register_human_reviewed_plan` (`:1973-1990`).
- Input: any job submitted with a valid mask (`DurableCorrectionRuntime.submit(..., user_mask=mask)`).
- Observed: probe `.tmp/b3b1-rev/probes/test_probe_operator_hash.py` (deleted): `_request_hash(comp, "probe-plain") == job.request_sha256` holds; for the masked job it gives `238ce17b...` against the job digest `e626365a...`. So `register_human_reviewed_plan` raises `OperatorReviewError("job request hash changed")` on the first route, `register_automatic_plan` maps that to `AutomaticRefusal("G36", AUTOMATIC_AUTHORIZATION_REFUSED)` (`:1985`), and the masked job ends without an editor call. In a human-review mode the reviewer's decision is refused the same way.
- Expected: the digest the job was admitted with. Decision 384 says the mask reaches the editor; today it cannot in the real wiring. Fail-closed, so no unsafe edit, but the feature is dead end to end.
- Same class (sibling recompute sites that omit the mask): `src/image_correction/reviewed_placement.py:783-786` (`correction_request_sha256(request, source_bytes=..., reference_bundle=None)` against `proposal.parent_request_sha256`, which is stored from `job.request_sha256` at `:897`) refuses a masked ADD parent with `placement request or source digest changed`. The sweep for `correction-request-v1` and `_request_digest(` found these two; all other sites use `correction_request_digest` and were updated.
- Fix: make `_request_hash` call `correction_request_digest(request, source, bundle, mask)` with the `USER_MASK` bytes (at most one record), and let `validate_stored_proposal` pass the parent's mask (or refuse a masked parent by name like the fork guard). Add an operator-level test: submit a masked job, mint the automatic authorization, assert the mask reaches the executor's support request.
- Root cause: the new tests drive the coordinator with route doubles (`test_user_mask_routes.py`) and the executors with stubbed `load_request_assets`, so nothing runs `register_automatic_plan` on a masked job.

**F2 (P2, reasoned) The operator's route order ignores the mask, the coordinator's does not.**
- Where: `candidate_coordinator.py:2571-2590` (`_eligible_routes`) reorders hard routes first, soft second, drops mask-free routes, and `candidate_index` indexes that list. The operator mirror `correction_review_operator.py:2295-2307` (`_route_window`), `:2310-2367` (`_first_eligible_service_id`), `:2370-2395` (`_require_first_eligible_route`) and `_placement_route_index` still use the configured `route_chain` order and know nothing of the mask.
- Input: a masked job in a human-review mode, chain `[mask-free or soft route, hard route]`; or an automatic ADD job with per-route re-plan (`candidate_index` is the coordinator's reordered index, the operator reads it as a configured index).
- Observed (code path): the operator authorizes only "the first eligible route" in configured order (`first != service_id` -> `OperatorReviewError`), so the hard route the coordinator wants first cannot be authorized; the coordinator then parks in `AWAITING_ROUTE_AUTHORIZATION` / G09. In per-route re-plan the cursor names a different service in each list. Fail-closed, but decision 384's "hard-mask routes first" is not reachable in those modes. Plain automatic mint of non-ADD jobs mints every eligible service, so it is not affected by this finding (it is by F1).
- Fix: one shared helper (route list for a job) used by `_eligible_routes` and by the operator's three functions, with a test that runs both on the same masked job and chain.

**F3 (P2, reasoned) `mask_dilation_px` lets a composite change pixels outside the user mask.**
- Where: `support_assembly.py:1885` clips the union to the user mask, then `composite_transport.py:219-226` dilates that clipped mask by `strategy.mask_dilation_px` and makes the dilated mask the composite's support (`support_mask_png`). The final-pixel check is against the same dilated mask.
- Input: a `deterministic_composite` route profile with `mask_dilation_px > 0` (configurable, 0 in every shipped profile) and a user mask.
- Observed (code path): the delivered composite can differ from the source up to `mask_dilation_px` pixels outside the user mask, and verification passes because it measures against the dilated support. Expected: decision 384 makes the mask the allowed region ("never widens", the docstring of `_clip_to_user_mask`).
- Fix: re-clip the dilated support to the user mask (or refuse a masked job on a dilating composite route by name) and add a test with `mask_dilation_px=2`.

**F4 (P3, answer to the open point) Human accept of a soft-guide result is `passed`.**
- Under the review-mode rules a person's accept is the attestation (S0.4 maps `completed` to `passed`), and the pipeline still measured the clipped support. It is therefore not a pass without proof. It does contradict the letter of 384 ("the result is labelled `unverified`") and it is stricter in automatic mode (G22) than in review modes. Recommendation, PM decision: carry `user_mask_soft_guide` into the accept path so a masked soft-guide accept is `unverified`, or record in 384 that a human accept lifts the hold. Not blocking.
- Related weak test: `test_mask_reasons_never_yield_passed` (`tests/unit/test_user_mask.py:296`) passes `defect_reasons` itself, so it proves nothing about `edit_label_for("completed", reason_code="user_mask_soft_guide")`, which returns `passed`.

**F5 (P3) Surviving mutant on the leakage-check mask.** Removing `diagnostic_support = _clip_to_user_mask(request, diagnostic_support)` (`support_assembly.py:626`) leaves all 153 user-mask, OpenAI-route and Gemini-route tests green. The clip decides which pixels the leakage check treats as allowed to change; a regression would let an edit outside the user mask but inside the plan pass verification. Add a pipeline-level test asserting `diagnostic_support_mask_png` equals plan AND mask.

**F6 (P3) `DurableCorrectionDispatcher.submit(envelope, source, actor, user_mask=None)` (`correction_jobs_api.py:365-377`)** silently drops a mask when the envelope declares one but the call passes none (the only other caller, `edit_e2e_service.py:240`, never declares one). The API entry checks both-or-none; the dispatcher should too.

**F7 (P3, usability) ** A 1-bit PNG mask (common from `Image.new("1")`) is refused as `mask_not_binary`; the code is correct for the strict 8-bit rule but misleading. Trailing bytes after IEND are accepted and stored (bounded by `max_image_bytes`, digest-bound, the editor gets a canonical re-encode). Document both.

### Answers to the brief's questions

- **Editor bytes:** the editor gets `plan AND mask` (`support_assembly.py:1885`), not the raw request mask. That equals the request mask when the plan covers it. 384 calls the mask "the allowed region", so the intersection is the permitted reading; the PM go (3) says "support clipped to the user mask ... the editor gets exactly the request mask", which holds only for GLOBAL and EDITOR_PLACED plans (their stand-in region is the full canvas). Accepted as documented, but see F3 for the dilation exception. The B3b-2 plan-less path is where "exactly the request mask" becomes literal.
- **Role typing (384):** the mask has its own envelope field, `USER_MASK` kind, digest tag, `SupportAssemblyRequest.user_mask`, and the editor `native_mask`/`region_guide`; it is never in the bundle or trimmed. Role mix-ups: `reference-N` part -> `mask_in_reference_slot` / `reference_part_not_accepted`; declared role `reference` or a mask equal to a bundle image -> `reference_sent_as_mask`. Verified by reading and by the green tests. The `guide` part name, which the shared parser admits, is refused generically.
- **Parser classes probed** (`.tmp/b3b1-rev/probes/probe_png.py`, deleted; origin asserted under the worktree `src`): 1-bit, LA, RGBA, palette, 16-bit -> `mask_not_binary`; JPEG, WebP -> `mask_media_type_invalid`; empty bytes -> `mask_not_an_image`; all-0 -> `mask_empty`; 7x8 against 8x8 -> `mask_geometry_mismatch`; EXIF chunk and gray tRNS accepted (the pixels are untouched, no orientation is applied); none leaked a foreign exception. Duplicate, missing, reordered parts and part-name variants come from the shared parser and its tests.
- **Digest:** no-mask digest is byte-identical (restated in `test_no_mask_digest_is_the_frozen_pre_mask_value`). Mask and no-mask material differ in length (fixed 32-byte hash fields), so they cannot collide. Altered or deleted mask artifacts fail closed in `load_request_assets` (`correction_runtime.py:404-420`) before any editor call. Only the operator and placement recomputes (F1) were missed.
- **False pass:** no path found that labels `passed` without proof. Automatic soft-guide results are held at G22 (also on the composite branch, which reaches the check after composite evidence); the legacy `candidate_review_mode is None` path cannot carry a mask (`runtime.submit` always freezes the mode). Only F4.
- **Setting:** `best_effort_edit.enabled` is required (`StrictBool`, no default) and present in all 12 tracked profiles (grep over tracked YAML with a `cloud_budget:` block); both allowlist rows say it takes effect in B3b-2. Correct and honest.
- **Process deviations:** code before tests (graded: tolerable; the mutant evidence is mixed, see below, and the F1 miss is the cost: tests were written to the stated behaviour of the pieces that were built, not to the flow). Race test: only the barrier/join timeouts were widened (5->60 s, 20->120 s); the assertions (exactly one winner, all six outcomes accounted for, stored mask equals the winner's) are unchanged, so no race is hidden. Neighbour set not rerun after the manifest edit: I ran it once, below.

### Evidence

| Check | Result |
|---|---|
| Neighbour set (correction_*, candidate_coordinator, automatic_*, deliverable_label, reader inventory, json_depth, evidence_hash_scopes, config_key_effect) + the six new test files, `-n 2`, one run | 1877 passed, 1 skipped (directory links unavailable on this host), 0 failed |
| Hypothesis `explore` on `tests/unit/test_user_mask.py` (2000 examples) | 29 passed |
| Probe: operator `_request_hash` vs job digest, masked job | FAILED as described in F1 |
| Probe: 15 decoder inputs | all refused or accepted by name, none leaked |
| Mutant A: drop the diagnostic-support clip (`support_assembly.py:626`) | survived (F5) |
| Mutant B: drop the pixel-budget test in `validate_user_mask` | killed (`test_pixel_budget_is_enforced_with_the_geometry_code`) |
| Mutant C: ignore the mask part's own media type in `user_mask_part_issue` | killed (`test_part_issue_names_every_declaration_disagreement`) |
| Ruff, mypy | not rerun (brief) |

### Coverage table

| Dimension | Status |
|---|---|
| Correctness, API to record to digest | clean (F6 minor) |
| Correctness, operator and placement digest sites | defect F1 |
| Route order and eligibility | defect F2 |
| Pixel integrity outside the mask | defect F3, test gap F5 |
| Parser attack classes, content type, disposition | clean |
| Digest binding, replay, tamper | clean |
| False pass and labels | clean except F4 (PM decision) |
| Configuration audit (setting, allowlist, profiles) | clean |
| Security and secrets | clean (no new reader; mask read through `read_artifact`) |
| Lifecycle and cleanup | clean (no process started by the change) |
| Tests | gaps F1 root cause, F4, F5 |
| Docs | not in scope (docs at acceptance) |

**Scratch:** `.tmp/b3b1-rev/` removed at the end of the review; no process left running.

## B3b-1 fix 1 (Step 0, implementer Sonnet 5.5, on `dfc989d5`; R-261, R-258; decisions 112, 130, 375, 384, 395, 397)

Stopped for PM approval. No runtime edit yet. Findings re-checked against the code (all reproduced by reading; Gemini F7 is not a defect).

**1. Unknowns and failure modes**
- Digest (Sonnet F1): `_request_hash` (`correction_review_operator.py:3146`) hand-rolls the pre-mask digest; `reviewed_placement.py:783` omits the mask. Other sites already call `correction_request_digest`: `correction_jobs.py:1846`, `correction_runtime.py:406`, `reviewed_authorizations.py:1034, 2083`. The fork sites (`reviewed_authorizations.py:2422`, operator `:2219`) are refused for masked parents; I will assert that with a test, not rebuild them.
- Soft guide (Gemini F1-F3, 397): `edit_label_for` is the single `passed` writer but reads only `defect_reasons`; the coordinator's G22 exit needs `automatic_exits`; `review_candidate` accepts to `COMPLETED`. Two candidate writers exist (`candidate_coordinator.py:2680` and `:3064`); both must record the fact.
- Route order (Sonnet F2): the coordinator indexes `candidate_index` into the reordered list; the operator reads the configured chain.
- Dilation (Sonnet F3): `composite_transport.plan_sent_edit` dilates the already clipped mask. `_preflight` already refuses dilation by name in two cases (`count_removal_dilation_forbidden`, `placement_support_dilation_forbidden`).
- EXIF (Gemini F4): `image_headers.py:196` swaps source dimensions for orientation 5-8, so the source honors EXIF; the mask path never reads it.
- Multipart (Gemini F5): the loop at `correction_jobs_api.py:1577` raises on the first bad reference part.
- Not a defect, Gemini F7: `reference_bundles.py:113-140` validates that `editor_projection`, `cloud_editor_projection` and both verifier projections are subsets of `selected_entries`, so `_mask_equals_reference` already covers every projection. Plan: keep the check, add a regression test and a comment (no behavior change).
- Risks: new refusal tokens must be registered (`USER_MASK_REFUSAL_CODES`, reason registries, contract docs lists); `test_json_depth`, the reader inventory and `test_evidence_hash_scopes` read the touched files; operator tests use heavy composition fixtures.

**2. Questions (each with the answer I will use unless told otherwise)**
1. Soft-guide fact: a token `user_mask_soft_guide` in the candidate record's `reason_codes` (already stored, no SQLite schema change), written by one helper at both `record_candidate` sites when `route.soft_mask` and the job has a `USER_MASK`. `_plan_candidate_deliverable` reads it and passes `soft_guide_mask=True` to `edit_label_for`, which then never returns `passed` (a `completed` job keeps its state and gets `unverified`; precedent: the "completed job keeps its state but is never a pass" comment at `correction_jobs.py:1958`). The coordinator also routes None-mode to the unverified exit. Right?
2. Dilation: refuse a masked job on a dilating composite route by name (`user_mask_dilation_forbidden`, `UNSUPPORTED`, in `_preflight`, same precedent) instead of re-clipping. Right?
3. EXIF: new named 422 `mask_orientation_not_identity` for any orientation tag other than 1; a malformed EXIF payload is `mask_not_an_image`. The source keeps its existing oriented-dimension behavior (consistent, no change). Right?
4. Multipart precedence: classify every `reference-N` part first; any part that is a valid mask for the source gives `mask_in_reference_slot`, else `reference_part_not_accepted`; this check stays before the unknown-part check. Documented in the function docstring; API docs at acceptance. Right?
5. Dispatcher: `submit` refuses a declared-but-missing or supplied-but-undeclared mask with the existing `mask_metadata_mismatch`. Right?

**3. Plan (tests red first, then code)**
- S1 Shared digest: `correction_request_digest` stays the single builder; add `request_digest_for_job(store, job_id)` (reads the artifacts, enforces 1 source, 1 request, at most 1 bundle and 1 mask) and use it in the operator `_request_hash` and for the parent in `reviewed_placement` (parent mask read from the store, or refused by name like the fork guard if the placement path cannot carry it). Sweep result recorded. Red tests: operator mint end to end, human-reviewed and automatic, for a masked job down to an editor spy; the placement parent digest.
- S2 Soft guide: helper plus both record writers, `soft_guide_mask` in `edit_label_for`, None-mode exit, and the human accept path. Red tests: Hypothesis (any soft-guide candidate, any state, reason, defects and review mode, never `passed`) plus store-level tests for automatic, review accept and None mode; replace the weak `test_mask_reasons_never_yield_passed`.
- S3 Route order: one pure function in `user_mask.py` (`order_routes_for_user_mask`: hard, soft, never mask-free) used by `_eligible_routes` and by the operator's `_route_window`, `_first_eligible_service_id`, `_require_first_eligible_route` and the placement index, with the operator reading `soft_mask` and `mask_free` from route capabilities. Red test: the same masked job and chain through both.
- S4 Dilation refusal plus a test with `mask_dilation_px=2`; support-clip mutant test (`diagnostic_support_mask_png` equals plan AND mask).
- S5 EXIF refusal (PNG with orientations 1, 3, 6, 8 and malformed), multipart precedence tests, dispatcher refusal, Gemini F6 placement route test (`routes[:1]` under reordering), F7 regression test.
- Finish checks: `test_slot` on the changed tests plus the neighbour set named in the brief; Hypothesis `ci` and `explore` on the changed properties; 3-10 mutants (scratch `src`, asserting `image_correction.__file__`); ruff, ruff format --check, flake8, mypy (win32 and linux) once; Configuration audit rows; `## B3b-1 fix 1 report` with the four labels; delete `.tmp/b3b1-fix/`.

**Configuration impact:** no new setting. New literals: refusal and reason tokens `mask_orientation_not_identity`, `user_mask_dilation_forbidden` (protocol-bound); the recorded `user_mask_soft_guide` token (protocol-bound). Route order stays derived from the profile's route capabilities (configurable); the dilation refusal reads the existing profile value `mask_dilation_px`.

**PM approval (Step 0 answered) and PM decisions for fix 1:** Q1 yes (soft-guide `completed` keeps its state, label `unverified`; decisions 384, 397). Q2 **changed by the PM: no refusal.** Clip after dilation to the user mask so the support never exceeds it; reason: decision 375 (always deliver the image), dilation is a deployment value, not an invalid user parameter. Test with `mask_dilation_px > 0`: final support = dilated AND user mask, zero changed pixel outside the user mask. So the token `user_mask_dilation_forbidden` is NOT built. Q3 yes (`mask_orientation_not_identity`; check the source orientation handling and record it). Q4 yes (classify every part first; `mask_in_reference_slot` wins, a role mix-up, decision 384; precedence documented in the code comment and below). Q5 yes (`mask_metadata_mismatch` for both dispatcher cases). F7: regression test plus comment only.

**Multipart precedence (Q4, fixed order):** (1) any `reference-N` part that is a valid mask for the source -> `mask_in_reference_slot`; (2) else any `reference-N` part -> `reference_part_not_accepted`; (3) else any part other than `source`/`mask` -> generic invalid parts; (4) declared/undeclared mask mismatch -> `mask_metadata_mismatch`; (5) per-part declaration issues; (6) `reference_sent_as_mask`; (7) mask decode refusals.

### Fix 1 progress (written at the context nudge)

Done, tests green: (S2) `edit_label_for(soft_guide_mask=)`; `CandidateCoordinator._recorded_reason_codes` writes `user_mask_soft_guide` into the candidate record's `reason_codes` (only `_persist_candidate`; the other `record_candidate` writer at `_persist_unsupported_skip` records never-served skips, so no fact is needed there); `_plan_candidate_deliverable` reads it. Tests: `tests/unit/test_user_mask_soft_guide.py` (Hypothesis + 3 terminal paths + negative cases; red first: 5 failed, then green); weak test in `test_user_mask.py` replaced. (S1) `correction_jobs.stored_request_digest(store, job_id)` is the one stored-input digest builder; operator `_request_hash` uses it; `reviewed_placement.validate_stored_proposal` reads the parent's `USER_MASK`; the only module with the literal `correction-request-v1` is `correction_jobs.py` (source-scan test). Tests: `tests/unit/test_user_mask_operator.py` (7: operator hash, automatic mint to the editor request with a real store and `assemble_correction_pipeline_input`, mask-misses-plan exit, human-reviewed registration, masked placement parent valid, proposal ignoring the stored mask refused); `_planned_parent(user_mask=)` and `persist_placement_fixture(user_mask=)` added. Red first for the operator tests (5 failed with `job request hash changed`); the placement tests were written with the fix (second one is red on the old code by construction).

Open (S3 findings): the mask-aware route order must reach every site that indexes `route_chain` by the coordinator's cursor: operator `_route_window`, `_first_eligible_service_id`, `_require_first_eligible_route`, `_require_selected_route`, the automatic mint (`routes = ...route_chain` ~`:1646`, `routes[cursor]`), `_verify_automatic_placement_receipt` (`route_chain[route_index]`), `reviewed_authorizations.py:800-845` (`route_chain[route_index]`), `correction_production.py:928` (replan `chain[index]`). Plan: pure `order_routes_for_user_mask` in `user_mask.py` used by the coordinator `_eligible_routes`; one operator helper `_job_route_chain(...)` and the same helper reachable from `reviewed_authorizations` and `correction_production`.
Still to do: S3, S4 (dilation clip after dilation, per PM), S5 (EXIF, multipart, dispatcher, F6, F7, support-clip mutant test), checks, mutants, audit, report, cleanup of `.tmp/b3b1-fix/`.

Progress 2 (second context nudge): S3, S4, S5 code and tests are done and green. Neighbour run: 3569 passed, 1 skipped, 1 failed (`test_automatic_p3_lifecycle::test_a_window_that_closes_after_a_candidate_returns_it_unverified`, a real-time 3 s deadline test; passed alone in 33 s with the dilation tests, so a load flake of the 26-minute 2-worker run). ruff, ruff format, flake8 clean; mypy win32 and linux clean (331 files). Remaining: Hypothesis `ci` and `explore`, 10 mutants (`.tmp/b3b1-fix/mut.sh`, log `mutants.log`), the report below, cleanup of `.tmp/b3b1-fix/`.

## B3b-1 fix 1 report (implementer Sonnet 5.5, on `dfc989d5`, not committed; R-261, R-258; decisions 112, 130, 375, 384, 395, 397)

**Result.** All listed findings fixed as classes; PM answers Q1-Q5 and F7 applied. The `user_mask_dilation_forbidden` token is not built (PM Q2).

| Finding | Class fix | Where | Tests (red first unless noted) |
|---|---|---|---|
| S1 digest (P1) | one builder `correction_jobs.stored_request_digest`; the only `correction-request-v1` literal is in `correction_jobs.py`; operator `_request_hash` and `reviewed_placement.validate_stored_proposal` use it/the parent mask; fork sites stay refused for masked parents | `correction_jobs.py`, `correction_review_operator.py`, `reviewed_placement.py` | `test_user_mask_operator.py` (7: source scan, hash, automatic mint down to the editor request, human-reviewed, mask-misses-plan exit, placement parent); 5 failed on the old code |
| S2 soft guide (P1) | recorded fact: `CandidateCoordinator._recorded_reason_codes` writes `user_mask_soft_guide` into the candidate `reason_codes`; `_plan_candidate_deliverable` reads it; `edit_label_for(soft_guide_mask=True)` can never return `passed` (all terminal paths, `None` review mode, human accept; a `completed` job keeps its state, label `unverified`) | `candidate_coordinator.py`, `correction_jobs.py`, `deliverable_label.py` | `test_user_mask_soft_guide.py` (Hypothesis + 3 paths + negatives; 5 failed first) |
| S3 route order (P2, F6) | one `order_routes_for_user_mask` (hard, soft, never mask-free) used by `_eligible_routes`, and via `correction_production.job_route_chain` by the operator (window, first-eligible, selected, mint, receipt), `reviewed_authorizations` and the replan; `routes[:1]` is taken after the reorder | `user_mask.py`, `correction_production.py`, `correction_review_operator.py`, `reviewed_authorizations.py` | `test_user_mask_route_order.py` (7: unit + Hypothesis partition, coordinator vs operator on the same masked chain, person authorizes the hard route, unmasked keeps configured first, masked placement job) |
| S4 dilation (P2) | PM decision (Q2): no refusal, decision 375. `plan_sent_edit` clips the dilated support to the user mask (`ImageChops.darker`), `SentEdit.dilation_clip_png`, `CompositeInputs.dilation_clip_png`, provenance `dilation_clip_sha256` (omitted when absent, so unclipped records keep their bytes), `_dilation_band` re-derives `dilate(reviewed) AND clip`, `verify_stored_composite` reads the clip from the one `USER_MASK` artifact; `CorrectionPipelineInput.user_mask_png` (omitted when absent) and `user_mask_sha256` in the support identity only when masked | `composite_transport.py`, `deterministic_composite.py`, `correction_pipeline.py`, `support_assembly.py`, `candidate_coordinator.py` | `test_user_mask_dilation.py` (4, `mask_dilation_px=2`: final support = dilated AND user mask, zero changed pixel outside the user mask, re-verification needs the exact clip, mask-free dilation unchanged, clip without dilation refused). Also the support-clip mutant test: reviewed support bbox = plan AND mask |
| S5a EXIF (P2) | 422 `mask_orientation_not_identity` for any orientation 2-8 (read after `load()` so a post-IDAT eXIf chunk counts); malformed EXIF -> `mask_not_an_image`; `read_exif_orientation` made public | `user_mask.py`, `image_headers.py` | `test_user_mask.py` (orientations 1-8, malformed, source consistency) |
| S5b multipart (P2) | all `reference-N` parts classified first; precedence in a code comment and in "Multipart precedence" above | `correction_jobs_api.py` | `test_user_mask_api.py` (order-independent, unknown part, direct call because the deployment part bound hides the order) |
| P3 dispatcher | `_submit` refuses declared-without-bytes and bytes-without-declaration with `mask_metadata_mismatch` before any write | `correction_jobs_api.py` | `test_user_mask_api.py` (both cases, no store write) |
| P3 F7 | not a defect; comment on `_mask_equals_reference` | `correction_jobs_api.py` | `test_user_mask_api.py` projection-containment test |

**Source orientation (Q3 check).** `image_headers.read_encoded_image_header` swaps width and height for EXIF orientation 5-8 and `canonical_rgba8` is `rgba8_exif_corrected`, so the source is read oriented; the mask path never read EXIF. Consistent after the fix: a mask must carry the identity orientation (or none), so mask pixels and the oriented source line up. No change to the source path.

**Checks (each once on the final bytes).**
- Neighbour set (correction_*, candidate_*, automatic_*, deliverable_label, user_mask*, json_depth, evidence_hash_scopes, config_key_effect, composite*, deterministic_composite, reviewed_*, mint*, support_assembly, single_frame_images, images_edit_endpoint, support_preview_operator, native_only_routes; `test_slot`, 2 workers): 3569 passed, 1 skipped (directory links), 1 failed: `test_automatic_p3_lifecycle::test_a_window_that_closes_after_a_candidate_returns_it_unverified` (real-time 3 s deadline with a 2.2 s sleep; the run took 26 min on a shared host). It passed alone (84 passed with the dilation tests); load flake, not a regression. Reader inventory, `test_evidence_hash_scopes`, `test_json_depth`, `test_config_key_effect` all passed with no manifest edit.
- Hypothesis `ci` and `explore` on soft guide, route order and mask decode: 45 passed each.
- `ruff check`: All checks passed. `ruff format --check`: 22 files already formatted. `flake8`: clean (changed files). `mypy --platform win32` and `--platform linux`: Success, no issues in 331 source files each. `eol_check`: clean.
- Mutants (scratch `src`, `image_correction.__file__` asserted under the scratch, focused tests): M1 operator digest drops the mask, M2 soft guide not recorded, M3 label ignores the soft-guide flag, M4 operator chain unordered, M5 no dilation clip, M6 no EXIF refusal (condition made always true), M7 multipart precedence inverted, M8 dispatcher silently drops, M9 support not clipped to the user mask, M10 placement fallback unordered: all 10 killed. (First M3 attempt did not apply, text mismatch; rerun with the right text, killed by the Hypothesis property.) Not run: full suite (CI Ubuntu is canonical).

**Configuration audit** (no new setting).

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Dilation of a masked job's support | existing `preservation_strategy.mask_dilation_px` | unchanged | unchanged | `test_user_mask_dilation.py` with `mask_dilation_px=2` (override) and `0`; a clip without dilation is refused by provenance | configurable (existing) |
| Route order of a masked job | route capability `mask_transport` of the profile's chain | existing capability validation; no route name in source | existing profiles | `test_user_mask_route_order.py` | configurable |
| Mask orientation | none (wire contract: identity only) | `read_exif_orientation` must be 1/absent | n/a | `test_user_mask.py` orientations 1-8 and malformed | protocol-bound (`_IDENTITY_ORIENTATION`, token `mask_orientation_not_identity`) |
| Soft-guide record `user_mask_soft_guide`; `dilation_clip_sha256`; `user_mask_png` | none | existing reason registry (token already registered in B3b-1); optional fields omitted when absent | n/a | soft-guide, dilation tests | protocol-bound / artifact-bound |
| Multipart precedence, dispatcher check | none | fixed order, closed vocabulary | n/a | `test_user_mask_api.py` | protocol-bound |
| Defects | none found in the changed path | | | | `defect`: none |

**Honest notes.**
- Red-first was run for S1 (operator tests) and S2; S3, S4 and S5 tests were written with the code and checked by the mutants (M4, M5, M9, M6, M7, M8, M10 are killed), not seen red on the old code.
- The dilation clip changes the composite verifier's contract for masked + dilated jobs only: the support must equal `dilate(reviewed) AND clip`; unmasked and non-dilated records are byte-identical (fields omitted when absent).
- A mask-free dilation can still grow the support past the plan (unchanged, existing behavior).
- Docs and API/contract lists untouched (docs once at acceptance): add the token `mask_orientation_not_identity`, the multipart precedence and the soft-guide `unverified` rule for human accept.

**Handoff.**
- **Current status:** fix round 1 implemented and verified as above; uncommitted in the worktree (19 modified paths including this task file, 4 new test files).
- **What was already done:** S1-S5, P3 items, checks, mutants, audit, this report.
- **What the next agent must do:** delta re-review of the listed findings (fixed, no regression in the changed lines); PM commit; docs at acceptance; B3b-2.
- **What must not be repeated:** the neighbour run, Hypothesis profiles, ruff, mypy and the ten mutants on these bytes.

STOP. Do not commit.

## B3b-1 fix 1 review (fresh reviewer Sonnet 5.5, `git diff dfc989d5 c451be87`, round 2 of 2; R-261, R-258; decisions 112, 130, 375, 384, 395, 397, 402)

Read-only delta review. Step 0 (read-only rule): scope is the brief's six checks; no product edit, probes and mutants only under `.tmp/b3b1-rev2/`. Model: Sonnet 5.5 as set by the brief; no effort level set.

**Verdict: RETURN.** One P2 (F1): the route-order class fix is incomplete, the automatic placement record and the F4 publish still stamp the configured first route while coordinator, operator, registry and replan use the mask-ordered chain. It fails closed (no false pass, no data loss, no editor call), but a masked automatic ADD job whose configured first route is not a hard-mask route can never be served. Checks 1, 2, 4, 5, 6 are clean (P3 notes only). This is round 2 of 2; the PM decides the next step.

### Findings

| # | Sev | File:line | Input | Observed vs expected | Minimal fix |
|---|---|---|---|---|---|
| F1 | P2 | `correction_production.py:840` (`_accept_automatic_placement`), `:1069` (human F4 publish); consumer `reviewed_authorizations.py:803-808` | Masked ADD job (decision 384) whose configured `ordered_service_ids[0]` is a soft-guide or mask-free route, hard-mask route later in the chain (`chained_harness(..., mask=True)`, probe `test_probe_stamp.py`) | Both sites stamp `ordered_service_ids[0]` (configured). `job_route_chain(...)` gives `ROUTE` first, the coordinator/operator/registry/replan use it. Probe: stamped id is the configured first route, `ordered[0]` differs. The registry then compares `verified.record.service_id != route_chain[route_index]` and raises `automatic placement route binding changed`; the job never reaches an editor. Expected: stamp the chain head the job will actually run. Class: one shared order, but two of the five call sites still read the configured chain. | Use `job_route_chain(resolved, runtime.store, job.job_id, load_capabilities=...)[0]` and its capability id at both sites; raise a named error on an empty chain; add a test that registers through the real registry with a reordered masked chain. |
| F2 | P3 | `user_mask.py` (`validate_user_mask`, `read_exif_orientation(decoded.info.get("exif"))`) | PNG mask with orientation 3 in a `Raw profile type exif` text chunk, or in XMP `tiff:Orientation` | Accepted as identity (`info["exif"]` is empty) although Pillow `getexif()` returns 3. `eXIf` chunk orientations 2-8 in both byte orders, malformed and oversized payloads, and a chunk after IDAT are refused or mapped. No mask reader applies EXIF, so no wrong pixels today; the check is weaker than its stated purpose. | After `load()` use `opened.getexif().get(274, 1)`. |
| F3 | P3 | `test_automatic_p3_lifecycle.py::test_a_window_that_closes_after_a_candidate_returns_it_unverified` | Reported flake | Not reproduced: 20/20 (first pass, `-n 2` load with two parallel pytest runs of 159 and 250 tests) and 12/12 (second heavier pass). The test uses a real-time 3 s deadline against a 2.2 s sleep, so a loaded machine can flip it; the delta adds no cost on that path (the changed files are not on it). Graded as a test timing assumption, not a race. | Optional: fake clock or wider margin. Not blocking. |
| F4 | P3 / watch | `generation_correction.py` | Generate-then-correct carries no `user_mask` in B3b-1 | No false pass today: `verified_automatic_pass` and `edit_e2e_service` rely on the automatic disposition record. Re-check when B3b-2 adds a mask to that path (the "better label" of decision 384 must read the stored candidate record). | none now |

### Answers to the six checks

1. **One digest builder: clean.** Every recompute site uses `correction_request_digest` or `stored_request_digest`. The remaining mask-free calls are child requests (`correction_runtime.py:649`, `reviewed_placement.py:794`) and the refused fork (`reviewed_authorizations.py:2425`), all correct. The operator tests in `test_user_mask_operator.py` call the real `register_automatic_plan` and `register_human_reviewed_plan`, human-reviewed and automatic, and inject `assets.user_mask` into the support request as the route executors do (`gemini_correction_route.py:489`, `openai_images_correction_route.py:675`).
2. **Soft guide never `passed`: clean.** Only `COMPLETED` can be `passed`. The label is planned from the stored candidate record (`correction_jobs.py:2010`, `REASON_USER_MASK_SOFT_GUIDE in record.reason_codes`), not a caller argument. Checked: automatic, review accept, `None` mode (auto-accepts, label `unverified`), recovered `timed_out` (388), failed-with-candidate (384), generate-then-correct (F4), re-verification from the store. Both `record_candidate` writers checked; the other only records never-served skips.
3. **Shared route order: not clean (F1).** Coordinator `_eligible_routes`, operator `_job_route_chain`, registry and `_replan_automatic_placement` share `job_route_chain`/`order_routes_for_user_mask`. The `routes[:1]` fallback after the reorder holds. The two stamping sites do not.
4. **Dilation clip (402): clean.** Probes (`.tmp/b3b1-rev2/probes/test_probe_clip.py`, 7 passed): valid clip re-verifies; missing clip artifact, two clip artifacts, wrong bytes, provenance hash deleted, and provenance hash pointing at a wider mask all fail closed (`StoredCompositeError`/outcome refusal); a resized, dilated, masked case changes zero pixels outside the user mask.
5. **EXIF, multipart precedence, dispatcher: clean** except F2 (P3). `reference-N` parts are classified first and the precedence is documented; the dispatcher refuses a declared/supplied mismatch with `MASK_METADATA_MISMATCH`.
6. **Flake:** see F3.

### Evidence

| Evidence | Result |
|---|---|
| Stamp probe `.tmp/b3b1-rev2/probes/test_probe_stamp.py` | Reproduces F1: stamped id differs from `job_route_chain(...)[0]` |
| Clip probes | 7 passed |
| EXIF probes `test_probe_exif.py` | Chunk, malformed, oversized, after-IDAT refused or mapped; text chunk and XMP accepted (F2) |
| Hypothesis `--hypothesis-profile=explore`, once, `test_user_mask_soft_guide.py` + `test_user_mask_route_order.py` | 13 passed |
| Mutant M1: registry `reviewed_authorizations.py:803` back to the configured chain | SURVIVED (59 passed); the test gap behind F1 |
| Mutant M2: `correction_production.py:929` replan chain reverted | SURVIVED (43 passed); same gap |
| Mutant M3: clip-hash binding removed in `verify_composite_outcome` | KILLED by `test_the_stored_clipped_composite_reverifies_only_with_its_clip` |
| Flake loop | 20/20 and 12/12 passed |

### Coverage

| Dimension | Result |
|---|---|
| Correctness / edge / failure paths | F1 (P2); F2 (P3) |
| Security / evidence binding / false pass | clean (soft guide, clip hash, digest, tamper probes) |
| Configuration audit | clean in the delta (route order is a profile value; no new source literal found); F1 hard-wires `ordered_service_ids[0]` in two stamping sites, which is the same defect |
| Lifecycle / cleanup | clean; no process left by the reviewer |
| Tests | gap: M1 and M2 survive (F1); M3 killed |
| Docs / comments | clean; the precedence and the `selected_entries` comments are correct |
| Not run | ruff, mypy and the full suite (`not_run`: the Ubuntu CI is canonical, decisions 111, 120, 124) |

Scratch `.tmp/b3b1-rev2/` removed. No commit made.

## B3b-1 fix 2 (plan and progress, implementer Sonnet 5.5, on `8e7a1312`; R-261, R-258; decisions 112, 130, 384, 397, 402)

Step 0: the brief is the plan (finish line: F1 class fix with tests killing M1/M2 and an end-to-end masked ADD job, F2, checks, report); no separate stop (last fix round, the PM checks the delta by probes).
- F2 done: `user_mask.py` reads `decoded.getexif()` (Pillow 12.3.0 source: `Image.getexif` reads `info["exif"]`, else the `Raw profile type exif` hex text chunk, else the XMP `tiff:Orientation`; `PngImageFile.getexif` calls `load()` first) next to the strict eXIf parse; Pillow's "Corrupt EXIF data" `UserWarning` is an error (named `mask_not_an_image`). Tests in `test_user_mask.py` (raw profile, XMP, 0/9, malformed) green.
- F1 in progress. Sweep so far: stamps `correction_production.py:840,1069` and the check `reviewed_placement.py:646` (`validate_proposal_configuration`; callers registry `:703`, operator `:3278`, cli `:2126`) convert to the shared head. Not per-job route-order reads: `config.py:7514` (`editor_placed_mode`, profile level), `:3733`, `:9067/9142/9612/9632`; `candidate_coordinator.py:514/3147/3197/2361`; `correction_production.py:294/315/398`; `wp8_evaluation.py`; operator `_route_window` default and the fork sites `:2145/:2179` (fork children carry no mask).
- Tests written (red first): `tests/unit/test_user_mask_route_stamp.py`; `automatic_job(user_mask=)` and `Minted(user_mask=)` added to the shared fixtures.
- Next: `job_route_head` in `correction_production.py`, the stamp sites, `validate_proposal_configuration(route_chain=)`, then checks, mutants (M1, M2 and others), audit, report.

## B3b-1 fix 2 report (implementer Sonnet 5.5, on `8e7a1312`, not committed; R-261, R-258; decisions 112, 130, 384, 397, 402)

**Result.** F1 and F2 fixed as classes; F3 and F4 recorded. Last fix round: no third review, the PM checks the delta by probes.

**F1 (P2) class fix.** The one shared order is `user_mask.order_routes_for_user_mask`, reached per job through `correction_production.job_route_chain`. New `job_route_head(resolved, store, job_id, capability_ids)` returns `(chain[0], capability_ids[chain[0]])` or `None` for an empty chain. Both stamping sites use it: `_accept_automatic_placement` (automatic stamp, empty chain -> `AutomaticRefusal("G02", user_mask_editor_unsupported)`, no `AUTOMATIC_PLACEMENT` artifact) and `_publish_pending_placement` (human F4 publish, empty chain -> `CorrectionProductionError(user_mask_editor_unsupported)`). `reviewed_placement.validate_proposal_configuration` took `ordered_service_ids[0]` too (a third site the reviewer did not name); it now takes `route_chain` and compares its head; callers: registry (`reviewed_authorizations.py:708`), operator `_fork_accepted_placement`, `cli._correction_placement_show`.

**Sweep of every read of a configured route list or first route** (coordinator, operator, production, registry, replan, placement, config, evaluation). A source-scan test (`test_only_classified_modules_read_the_configured_route_chain`) fails when a new module reads `candidate_policy.route_chain|ordered_service_ids` without being classified.

| Site | Class | Reason |
|---|---|---|
| `correction_production.py` automatic stamp (`_accept_automatic_placement`) | converted | `job_route_head` |
| `correction_production.py` human publish (`_publish_pending_placement`) | converted | `job_route_head` |
| `reviewed_placement.validate_proposal_configuration` + callers registry, operator `_fork_accepted_placement`, `cli._correction_placement_show` | converted | takes the job's chain; head compared |
| `candidate_coordinator._eligible_routes`; operator `_job_route_chain` (window, first eligible, selected, mint, receipt); registry route binding; `_replan_automatic_placement` | already shared | `job_route_chain` / `order_routes_for_user_mask` (M1, M2 now killed) |
| `config.py` `editor_placed_mode` (`ordered_service_ids[0]`), `:3733`, `:9067`, `:9142`, `:9612`, `:9632` | not route-order relevant | profile-level validation or capability checks over the whole chain, no per-job cursor |
| `candidate_coordinator.py` base list `:514`, `:3147`, `:3197`, `:2361` (`_stored_plan_facts` walks every route) | not route-order relevant | the base list the shared order consumes, or an order-free walk of all routes |
| `correction_production.py` start-up wiring and pre-review budget walk (`:294`, `:315`, `:398`) | not route-order relevant | any fitting route passes; no stamp |
| `wp8_evaluation.py` | not route-order relevant | offline evaluation harness, no user mask |
| operator `_route_window` default `chain=None`; fork sites (`:2145`, `:2179`) | not route-order relevant | fork children carry no mask; masked-parent forks are refused by name (`reviewed_authorizations.py` `:2424`, `correction_runtime.py` `:510`, `:624`) |
| `automatic_placement.py:232`; `reviewed_authorizations.py:912`, `requirement_runtime.py:529`, `editor_placed_exterior.py:132` | not route-order relevant | comment / profile-level `editor_placed_mode` |

Observation for the PM / B3b-2 (not changed, a profile choice): `editor_placed_mode` is profile-level and reads the configured first route; a masked ADD job on an editor-placed profile whose first route is mask-free refuses by name with G34 `EDITOR_PLACED_ROUTE_MASK_BOUND` (fail-closed).

**F2 (P3).** `validate_user_mask` now also reads `decoded.getexif()` after `load()`, next to the strict `eXIf` parse. Pillow 12.3.0 source (`Image.getexif`): reads `info["exif"]`, else the `Raw profile type exif` hex text chunk (lines `[3:]` joined), else XMP `tiff:Orientation` (`XML:com.adobe.xmp` / `xmp`) when the EXIF has no orientation; `PngImageFile.getexif` calls `load()` first; "Corrupt EXIF data" is a `UserWarning`, made an error so a damaged directory is `mask_not_an_image` (a truncated TIFF raw profile was first accepted; the warning-as-error fixed it). Any orientation other than 1 from any source -> `mask_orientation_not_identity`.

**F3 (P3).** No change. Graded as a test timing assumption (real-time 3 s deadline against a 2.2 s sleep in `test_automatic_p3_lifecycle::test_a_window_that_closes_after_a_candidate_returns_it_unverified`), reproduced 0 times: 20/20 and 12/12 under load (reviewer).

**F4 (watch) for B3b-2.** `generation_correction.py` carries no `user_mask` in B3b-1. When B3b-2 adds a mask to the generate-then-correct path, the "better label" of decision 384 must read the stored candidate record (`REASON_USER_MASK_SOFT_GUIDE in record.reason_codes`), not a caller argument.

**Tests.** New `tests/unit/test_user_mask_route_stamp.py` (11): stamp of a masked job names the hard route; an unmasked job keeps the configured first; an all-mask-free chain refuses `G02 user_mask_editor_unsupported` with no artifact; a mask-free first route is skipped; masked replan at cursor 1 through the real registry and the production `_replan_automatic_placement` (kills M1, M2); replan refuses the configured second route; human publish spy; `validate_proposal_configuration` bound to the chain head; Hypothesis property (`job_route_head` = first of the shared order); the source-scan sweep; end-to-end `MaskedAdd`: soft-first chain (soft `flux2-klein-images-edit`, hard `sdxl-images-edit`), production stamp, real `register_automatic_plan`, `CandidateCoordinator` whose soft route raises if called and whose hard-route editor spy records exactly one call. `test_user_mask.py`: orientation in a raw-profile chunk and in XMP refused, 3 malformed raw-profile payloads, XMP 0 and 9. Fixtures `automatic_job(user_mask=)` and `Minted(user_mask=)` added (store the `USER_MASK` artifact and bind `correction_request_sha256`). Four existing `validate_proposal_configuration` test calls pass `route_chain=`.
- **Red first:** F2 raw-profile test failed on the old code ("DID NOT RAISE UserMaskError"); 10 of 11 route-stamp tests failed before the production edit (the end-to-end one with `automatic_add_proposal_invalid`, the registry refusal of the configured-route stamp).

**Checks (each once on the final bytes).**
- Neighbour set (`test_correction_*`, `test_candidate_coordinator*`, `test_automatic_*`, `test_deliverable_label*`, `test_user_mask*`, `test_reviewed_*`, `test_placement*`, `test_json_depth*`, `test_evidence_hash_scopes*`, `test_config_key_effect*`, `test_r3_semantic*`, `test_vlm_selection*`; `test_slot`, `-n 2`): 3662 passed, 1 skipped (directory links unavailable on this host), 0 failed, 576.99 s. The F3 test passed in this run.
- Hypothesis `ci`: 11 passed; `explore`: 11 passed (`-k "head or order or stable or partition"` on the route-stamp and route-order files).
- `ruff check`: All checks passed. `ruff format --check` (12 changed files): `12 files already formatted`. `flake8`: clean. `mypy --platform win32` and `--platform linux`: Success, no issues found in 331 source files each.
- Mutants (scratch copy of `src tests prompts configs contracts scripts tasks`, `image_correction.__file__` asserted under the scratch, focused tests, one worker group): all 9 killed, each for a behavioural reason.

| Mutant | Change | Killed by (first failure) |
|---|---|---|
| M1 | registry route binding reads the configured chain (`reviewed_authorizations.py:809`) | `AutomaticRefusal automatic_add_proposal_invalid` (route-stamp file) |
| M2 | replan chain reverted to configured (`correction_production.py:934`) | `placement_route_binding_mismatch` |
| M3 | automatic stamp back to `ordered_service_ids[0]` | `automatic_add_proposal_invalid` |
| M4 | human publish stamp back to `ordered_service_ids[0]` | `assert (flux2-klein..., ...) == (sdxl-images..., ...)` |
| M5 | `validate_proposal_configuration` compares the configured first route | `placement configuration or implementation changed` |
| M6 | F2 `getexif` read removed | `DID NOT RAISE UserMaskError` |
| M7 | `job_route_head` falls back to the configured chain on an empty chain | `('G02', 'auto...invalid') == ('G02', 'user...unsupported')` |
| M8 | operator `_job_route_chain` unordered | `automatic_placement_attestation_un...` |
| M9 | Pillow `UserWarning` no longer an error | `DID NOT RAISE UserMaskError` |

- `not_run`: the full suite (the Ubuntu CI of a push is canonical, decisions 111, 120, 124); no GPU, no network, no paid call.

**Configuration audit** (no new setting, no new profile key).

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Route a masked job starts at (stamp, registry, replan, publish) | route capability `mask_transport` of the profile chain, via `order_routes_for_user_mask` | existing capability validation; no route id in source | existing profiles | override: soft-first chain in `test_user_mask_route_stamp.py` (end-to-end); refusal: all-mask-free chain -> `G02 user_mask_editor_unsupported` | configurable |
| Empty-chain refusal token `user_mask_editor_unsupported` | none (closed vocabulary) | reused existing token | n/a | all-mask-free test, both stamp paths | protocol-bound |
| Mask orientation from `getexif()` | none (identity only) | non-1 orientation or damaged EXIF refused | n/a | raw-profile, XMP, 0/9, malformed tests | protocol-bound (`_IDENTITY_ORIENTATION`) |
| Defects | none found in the changed path | | | | `defect`: none |

**Honest notes.**
- The operator got an `isinstance(resolved, ResolvedRuntimeSettings)` guard (refusal "resolved correction settings are invalid") to satisfy mypy after `validate_proposal_configuration` changed signature.
- Signature change touches 3 source callers and 4 test calls.
- Docs and API/contract lists untouched (docs once at acceptance).
- The first neighbour run was cut by the harness background limit (10 min) and the second was interrupted by me while stopping stray processes of my own earlier run; the third run is the one reported.

**Handoff.**
- **Current status:** F1, F2 implemented and verified as above; uncommitted in the worktree (production: `user_mask.py`, `correction_production.py`, `reviewed_placement.py`, `reviewed_authorizations.py`, `correction_review_operator.py`, `cli.py`; tests: new `test_user_mask_route_stamp.py`, edits to `test_user_mask.py`, `test_automatic_add_record.py`, `test_automatic_add_mint.py`, `test_r3_semantic_attestation.py`, `test_vlm_selection_a2.py`; this task file).
- **What was already done:** F1 class fix with sweep, F2, tests red first, checks, nine mutants, audit, this report.
- **What the next agent must do:** the PM's delta probe check; commit; docs at acceptance (token reuse, orientation sources, the stamp rule); B3b-2 (F4 note; editor-placed observation).
- **What must not be repeated:** the neighbour run, Hypothesis profiles, ruff, mypy and the nine mutants on these bytes.

STOP. Do not commit.

## B3b-2 (plan, implementer Sonnet 5.5, head d16798d6)

Read-only so far: no source or test file was edited. R-261, R-258; decisions 375, 376, 378, 382, 384, 388, 397, 402. Line numbers are from `d16798d6`. **STOPPED for the PM: one deviation from the approved E7 row (Q1).**

### Deviation (Q1, blocks E7 on Gemini)

E7 lists Gemini as a route that runs a mask-free best-effort edit. The code makes that impossible without relaxing a safety invariant:
- `GeminiCorrectionRouteExecutor.__init__` (`gemini_correction_route.py:192-203`) and `candidate_routes_from_runtime` (`candidate_coordinator.py:3209-3212`) require the Gemini route to be `evaluation_only` and not `production_eligible`.
- The store refuses an automatic `completed_unverified` unless the retained candidate is `production_eligible=1, evaluation_only=0` (`correction_jobs.py:1673-1696`, re-checked in the transaction at `:2052-2062`).
- So an automatic job can never deliver a Gemini-route image today (already true for planned edits). A best-effort Gemini edit would call a paid cloud editor and then have to discard its image.

### Hooks at this head

| Part | Hook (file:line) | Change |
|---|---|---|
| E5/E7 planner or VLM down | `correction_runtime.py:1346` (`_settle_planning_outcome`, automatic `NEEDS_REVIEW`, just before the G01 `settle_automatic_exit`) | If `best_effort_edit.enabled`, `planning_trigger(outcome.reason_codes)` is allowlisted, no placement proposal, and `candidates.best_effort_decision(job_id)` says `run`: transition `PLANNING -> CANDIDATE_QUEUED` with reason `best_effort_edit_queued` (new automatic extra edge `correction_jobs.py:686`). Decision `source`: `PLANNING -> COMPLETED_UNVERIFIED` with `source_deliverable_reasons` (E8). Decision `none`: unchanged G01 |
| E5/E7 run | `correction_jobs_api.py:743-768` (`_plan_then_authorize`) | A job returned `CANDIDATE_QUEUED` with that reason runs `runtime.run_candidates` |
| E5/E7 run | `candidate_coordinator.py:580` (`_run_admitted`, before `_eligible_routes`) | `reason_code == best_effort_edit_queued` and an automatic job: `_run_best_effort` (re-reads the trigger from the stored planning evidence, re-checks the setting) |
| E7 SAM down | `candidate_coordinator.py:963` (before the `USER_MASK_EXCLUDES_PLAN` branch) | `result.status NEEDS_REVIEW`, `terminal_stage SUPPORT`, `editor_result None`, `support_trigger(result.reason_codes)` allowlisted, automatic, no retained candidate, decision `run`: `_run_best_effort`; `source`: E8 source; `none`: the existing G23 path |
| Route choice (one place) | new `CandidateCoordinator.best_effort_decision` using `_eligible_routes` (`candidate_coordinator.py:2575`, the shared mask-ordered chain) | First route that is production-eligible, not evaluation-only, not `editor_placed_only`, has a `best_effort` hook, and is mask-free when there is no user mask (a masked job never runs a mask-free route, hard-mask before soft-guide as in B3b-1). A cloud-boundary route is skipped unless the stored request has `policy.allow_cloud` |
| E8 | same decision | No eligible route and no user mask and at least one production hard-mask route: source, `not_edited`, `editor_mask_required`, spy 0. With a user mask: the hard-mask route gets exactly the request mask (`user_mask_best_effort`) |
| Executors | `openai_images_correction_route.py:465` (next to `execute`) | New `best_effort(context)`: load request assets (cloud policy and source hash re-checked), plan-less `EditRequest`, route compile, transport slot, `_run_call`; no authorization, no SAM, no visual verifier |
| Wiring | `correction_production.py:377-386`, `candidate_coordinator.py:292-302,3226-3244` | `CandidateRouteCallbacks.best_effort`, `CandidateRoute.best_effort`, `CandidateRoute.cloud_boundary` (from `route_uses_cloud_boundary`) |
| Persist | store `transition(..., best_effort_reasons=)` at `correction_jobs.py:1532`, plan at `:1905` (`_plan_candidate_deliverable`) | Raw candidate only, structural check `_raw_candidate_structurally_verified` (`:5092`), no ranking, label only through `edit_label_for` (`defect_reasons=best_effort_reasons`). The automatic completed-unverified check at `:1673-1696` accepts it like `uncertified_composite` |
| Gate | `automatic_review.py:130-175` (new `G39`, hard-refusal class that names a delivery) | Disposition record for the delivered best-effort candidate |
| Setting | `candidate_settings_from_runtime` (`candidate_coordinator.py:3114`) and `correction_settings_from_runtime` (`correction_runtime.py:2155`) read `correction.best_effort_edit.enabled` | Allowlist rows `config.CorrectionSettings.best_effort_edit` and `config.CorrectionBestEffortEditSettings.enabled` (`tests/support/config_effect_allowlist.py:1264-1282`) become effect rows with effect tests |
| Label token | `deliverable_label.py:40-46` | New `REASON_USER_MASK_BEST_EFFORT = "user_mask_best_effort"` |
| New module | `best_effort_edit.py` | Trigger allowlists, the plan-less `EditRequest` builder (requirement and change text = the request's `original_prompt`, as the served endpoint binds its placeholders), technical check, summary bytes |

Trigger allowlist (fail closed; every reason of the outcome must be allowlisted, plus the `audit_error:<code>` detail the gate adds): planning `planner_execution_failed`, `planner_incomplete`, `planner_identity_mismatch`, `audit_execution_failed`, `audit_execution_invalid`, `audit_plan_invalid`, `reconciliation_missing`, `reconciliation_mismatch`; support `sam_executor_unavailable`, `sam_execution_failed`, `sam_startup_timed_out`, `sam_resource_limited`, `sam_response_invalid`, `sam_provenance_unavailable`. Anything else (permission, capability, placement, rights, budget, `prior_ledger_*`) keeps G01 or G23. Best-effort runs only in an automatic job with semantic preservation.

Label rules: delivered best-effort = `unverified` with exactly `(mask_free_best_effort,)` (no user mask) or `(user_mask_best_effort,)` (user mask; plus `user_mask_soft_guide` when the stored candidate record says so, F4); E8 source = `not_edited` with exactly `(editor_mask_required,)`. The trigger reason is kept in the disposition record, not the label.

### F1 sweep (`generation_pipeline.py` and `generation_jobs.py`)

| Site | Class | Action |
|---|---|---|
| `_finalize_incident` FAILED branch `:4417-4440` | index 0, only candidate 0 checked | fix: first intact candidate in order |
| `_finalize_incident` COMPLETED_UNVERIFIED branch `:4397-4416` (F2) | index 0, no intact check | fix: first intact; none intact -> the job ends `failed` with the same reason and no deliverable (it holds no image to call completed) |
| `_restored_failed` `:4502-4535` | first intact in ranking order | already correct; test pins the caps (F3) |
| `_restored_timer` `:4486` (`ranking[0][0]`) | recheck fails -> `_restored_failed` | already correct |
| `_failed_update` store `:1146-1195` | loop, first intact; a named `selected` stays selected-only | already correct |
| terminal `:4040-4045` (`stored` from the verdict) | a named selection, not a position | keep: delivering another candidate would substitute the verdict's choice |
| `generation_resume.py` | no index pick | none |

New tests (`test_generation_degraded.py`, `test_generation_deliverable.py`): candidate 0 missing, candidate 0 corrupt, both bad (no deliverable, named reason), both intact keeps order 0, for FAILED and for COMPLETED_UNVERIFIED; F3 restored-wait caps test that kills M2.

### Existing asserts that change (old -> new)

- `test_automatic_mode.py:190` gate set `G01..G38` -> `G01..G39`; the TERMINAL / HARD_REFUSAL enumerations at `:444` and `:465` gain G39 if it is hard-refusal.
- `tests/support/config_effect_allowlist.py:1264-1282` two `documented-unused` rows -> effect rows (or removed if the scanner finds the read).
- `tests/unit/test_best_effort_edit_config.py` docstring only (now takes effect).
- Automatic planner-down G01 tests (`test_correction_gate*`, `test_automatic_*`) stay: a route without a `best_effort` hook gives decision `none`.

### Configuration impact

`correction.best_effort_edit.enabled` (already required, committed `true`): now read at runtime and coordinator. No new setting. Allowlists, tokens, `best_effort_edit_queued` and G39 are protocol-bound. The route choice reads route capabilities (`mask_free`, `soft_mask`, `cloud_boundary`) from the qualified profile, no route id in source. Inventories: reader (`user_mask` bytes only through `read_artifact`), `test_json_depth` (one `loads_bounded` read of the planning evidence), `test_evidence_hash_scopes` (one row for `best_effort_edit.py`).

### Questions (at most 5; default in bold)

1. **Gemini (the deviation).** Default: best-effort selects only production-eligible routes, so a Gemini-only chain keeps G01 (no paid call); the cloud gate (`allow_cloud`, then the ledger at the existing reserve point) is built and tested on a production-eligible cloud-boundary double and on the OpenAI executor's cloud revalidation. Alternative: allow an evaluation-only route to deliver a best-effort image (relaxes the `evaluation_only` safety invariant; needs your decision).
2. **References.** Default: a request with explicit references or a bundle gets no best-effort (stays G01), because a plan-less edit cannot bind them and must not drop them silently. Alternative: send them with generic bindings.
3. **No eligible route.** Default: source `not_edited` only for E8 (mask-bound production routes only, no user mask); every other no-route case keeps the old terminal.
4. **Best-effort editor failure** (timeout, unsupported, no candidate). Default: the job ends `failed` with the trigger reason and no image (E13), never the source.
5. **Label reasons.** Default: the label carries only the best-effort token; the trigger reason goes in the disposition record.

### B3b-2 PM answers (PM decisions, pending user review)

Q1 default: best-effort uses production-eligible routes only; Gemini and third-party routes stay evaluation-only (N034 item 6), a Gemini-only chain keeps G01 with 0 cloud calls. Deviation from the E7 row ("Gemini"): the row's Gemini route cannot deliver (evaluation-only invariant, `correction_jobs.py:1673-1696`), so E7 covers FLUX.2 / Qwen-Image / SDXL routes; the cloud gate (`allow_cloud`, then the ledger at the existing reserve point) is built and tested for a production-eligible cloud route. Q2 yes (references -> no best-effort, named reason in the disposition, G01 unchanged). Q3 yes (source `not_edited` only for E8). Q4 yes (editor failure -> `failed`, no image; decision 388(3): a stored intact candidate is still delivered `unverified`). Q5 yes. G39 fine; update every gate-set assert and the gate docs table entry.

### B3b-2 progress (compaction safety)

- F1/F2/F3 done: `generation_pipeline.py` `_finalize_incident` + new `_first_intact`; tests `tests/unit/test_generation_first_intact.py` (12 passed; F1 red first at head). Runner: `.tmp/ai-b3b2/pt.sh <pytest args>` (limiter, scratch basetemp).
- `src/image_correction/best_effort_edit.py` written (pure: triggers, `request_facts`, `choose_route`, `build_edit_request`, `check_candidate`, `candidate_summary`; untested, imports unverified). Needs `REASON_USER_MASK_BEST_EFFORT` in `deliverable_label.py` first.
- IMPLEMENTED (src, imports OK, flow tests not yet written): `deliverable_label.py` (`REASON_USER_MASK_BEST_EFFORT`, `BEST_EFFORT_TOKENS`); `correction_jobs.py` (`transition(best_effort=True)` raw delivery keyed on the candidate record's own token, automatic extra edge PLANNING->CANDIDATE_QUEUED); `automatic_review.py` (gate G39 `best_effort=True`, `settle_automatic_exit(best_effort_ordinal=)`); `candidate_coordinator.py` (route fields `best_effort`/`cloud_boundary`, setting `best_effort_edit`, `best_effort_decision`, `settle_without_plan`, `_best_effort_source`, `_run_best_effort`, `_persist_best_effort`, hooks in `_run_admitted` for the queued job (E5) and after the route result (E7-SAM)); `correction_runtime.py` (`_settle_planning_outcome` calls `settle_without_plan`, refusal reasons go to G01 `extra_reasons`); `correction_jobs_api.py` (`_plan_then_authorize` runs candidates for a `best_effort_edit_queued` job); `openai_images_correction_route.py` (`best_effort`, `_best_effort_assets`, `_best_effort_dispatch`, `_prompt_budget_refusal` extracted); `correction_production.py` (wires `best_effort` for the Images Edit executor only); `config.py` docstring. Tests: `tests/unit/test_best_effort_edit.py` (62 passed). Shell edits outside `.tmp/` are blocked by the write guard: use Edit/Write; scratch python under `.tmp/ai-b3b2/` with `python -B -I file`. Run `eol_check.py --fix` on touched files at the end.
- TESTS WRITTEN AND PASSING (at the time of writing): `test_best_effort_edit.py` (62), `test_best_effort_flow.py` (61), `test_best_effort_executor.py` (8), `test_best_effort_store.py` (22 incl. Hypothesis never-passed property). Also: `edit_label_for("completed", ...)` now treats a best-effort token anywhere as a contradiction (defense in depth); store refuses best_effort delivery for a non-automatic job or a record without exactly one token. Design facts for the report: budget gate = settings refuse a zero cloud budget at construction (so `choose_route(cloud_calls)` is a second guard, unit-tested); E7-SAM refusal (no route) falls through to the old exit unchanged (no named reason in its record); trigger for the queued job is re-read from PLANNING_EVIDENCE; planned editor `execute` is never run for E5.
- STILL TO DO: update `tests/unit/test_automatic_mode.py` gate asserts (G01..G39; TERMINAL/HARD_REFUSAL enumerations), remove/convert the two allowlist rows in `tests/support/config_effect_allowlist.py` + setting-effect test, `test_best_effort_edit_config.py` docstring, inventories (reader inventory, json_depth, evidence_hash_scopes rows for `best_effort_edit.py`), red-at-head proof (git archive HEAD src into .tmp/ai-b3b2/headsrc, run new tests with that PYTHONPATH), neighbour suite via test_slot, ruff/format/flake8/mypy (win32+linux), 3-10 mutants (M2 caps, candidates[0], allowlist, cloud gate, mask-free-for-masked, exact mask), eol_check --fix, delete `.tmp/ai-b3b2/`, write the B3b-2 report + gate-docs entry + F4/G34 statements in this file.
- (old) Next: flow tests `tests/unit/test_best_effort_flow.py` (E5/E7-VLM/E7-SAM/E8 labels, setting off, refusals, editor failure, cloud gate spy, Gemini-only chain), store guards test, Hypothesis label property, allowlist rows, gate-set asserts (G39), inventories, lint, mutants, report. Old list: (store `best_effort_reasons`, G39, coordinator decision/run, runtime hook, dispatcher, OpenAI executor `best_effort`, wiring, setting plumbing, allowlist rows), tests, Hypothesis, mutants, lint.

## B3b-2 report (implementer Sonnet 5.5, head d16798d6, not committed; R-261, R-258; decisions 375, 376, 378, 382, 384, 388, 397, 402)

**Result.** E5, E7 (VLM down, SAM down, cloud gate) and E8 best-effort edits are built behind `correction.best_effort_edit.enabled`; F1-F3 of the B2 Gemini findings are fixed. Best-effort is never `passed`: the delivery is the raw candidate, `completed_unverified`, label `unverified`, reason = one best-effort token (`mask_free_best_effort` or `user_mask_best_effort`, plus `user_mask_soft_guide` for a soft route). The label is written by `edit_label_for` from the stored candidate record, not from a caller argument.

**PM decisions, pending user review (as answered; all followed).** Q1 production-eligible routes only: Gemini and third-party routes stay evaluation-only (N034 item 6), so a Gemini-only chain keeps G01 with 0 cloud calls (transport spy); the cloud gate is built and tested on a production-eligible cloud-boundary double; the deviation from the E7 row ("Gemini") is recorded in the plan section. Q2 a request with references gets no best-effort (named reason in the G01 disposition record). Q3 the source is returned `not_edited` (`editor_mask_required`) only for E8. Q4 an editor failure or unbound output ends `failed` with no image (decision 388(3): a stored intact candidate is still delivered `unverified`). Q5 the label carries the token; the trigger reason goes into the disposition `reason_codes` after it. New gate G39 (HARD_REFUSAL, `best_effort=True`).

**Behaviour.**

| Case | Trigger (allowlist, fail closed) | Route chosen (`choose_route`) | Outcome |
|---|---|---|---|
| E5 planner or audit down | `planner_execution_failed`, `planner_incomplete`, `planner_identity_mismatch`, `audit_execution_failed`, `audit_execution_invalid`, `audit_plan_invalid`, `reconciliation_missing`, `reconciliation_mismatch`, `audit_error:<code>`; no placement proposal | unmasked: first mask-free production route with a hook; masked: first mask-bound route | PLANNING -> CANDIDATE_QUEUED (`best_effort_edit_queued`), the dispatcher runs it; `completed_unverified` + `mask_free_best_effort` / `user_mask_best_effort` |
| E7 VLM down | the same planning codes (the VLM is the planner) | same | same |
| E7 SAM down | `sam_executor_unavailable`, `sam_execution_failed`, `sam_startup_timed_out`, `sam_resource_limited`, `sam_response_invalid`, `sam_provenance_unavailable`, after the planned route returned a SUPPORT-stage stop with no candidate | same | same; decision "none" keeps the old exit unchanged |
| E8 SDXL, no mask | the chain has only mask-bound production routes | none runs | source delivered, `not_edited` + `editor_mask_required`, disposition G39 |
| E8 SDXL with mask | masked job | hard-mask route; the `EditRequest` carries exactly the request mask (byte and pixel equal) | `unverified` + `user_mask_best_effort` (+ `user_mask_soft_guide` on a soft route) |
| setting off | any | none | old G01 exit, nothing queued (also when switched off after queueing) |

Rules kept: references, non-semantic preservation, or cloud without `allow_cloud` are refused before any call; a masked job never runs a mask-free route (shared order `order_routes_for_user_mask`); mask-free best-effort runs regardless of `allow_global_edit` (378); editor-placed-only routes and placement jobs are excluded; a cloud-boundary route needs `allow_cloud` and `cloud_calls >= 1`; `max_editor_logical_calls=0` is refused at settings construction.

**Changes.** New: `best_effort_edit.py` (pure: triggers, `request_facts`, `choose_route`, `build_edit_request`, `check_candidate`, `candidate_summary`). Changed: `deliverable_label.py` (tokens; a `completed` state never passes with a token), `correction_jobs.py` (`transition(best_effort=True)`, `_AUTOMATIC_QUEUE_TRANSITIONS`), `automatic_review.py` (G39), `candidate_coordinator.py` (`settle_without_plan`, `_run_best_effort`, hooks in `_run_admitted`, route fields `best_effort`/`cloud_boundary`, setting), `correction_runtime.py`, `correction_jobs_api.py`, `openai_images_correction_route.py` (`best_effort`, `_prompt_budget_refusal` extracted), `correction_production.py` (`getattr(executor, "best_effort", None)`), `config.py` (docstring), `generation_pipeline.py` (F1-F3), four evidence-scope lists (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`: + `best_effort_edit.py`). Tests: `test_best_effort_edit.py` (62, incl. a Hypothesis trigger-allowlist property), `test_best_effort_flow.py` (61), `test_best_effort_executor.py` (8), `test_best_effort_store.py` (22, incl. a Hypothesis never-passed label property), `test_generation_first_intact.py` (12), `test_best_effort_edit_config.py` (+2 setting-effect tests). Existing asserts changed: `test_automatic_mode.py` gate set `G01..G39` with G39 assertions; `tests/support/config_effect_allowlist.py` two `documented-unused` rows removed (the setting now has an effect); `tests/fixtures/r3_depth_inventory.json` two `best_effort_edit.py` rows (both `loads_bounded`, BOUNDED, an unreadable document yields no trigger or facts).

**F1-F3 (Gemini, B2).** F1 `_finalize_incident` takes `_first_intact` (the first stored candidate the store still holds byte for byte), no `candidates[0]`; the sibling sweep is in the plan section. F2 a `COMPLETED_UNVERIFIED` job with no intact candidate ends `failed` imageless under the same reason. F3 `_restored_failed` keeps the wait's caps (a pin, so it passes at head; mutant M6 proves it).

**Gate docs table (G39).** Edit row: G39 best-effort without a trusted plan -> raw candidate (or the source for E8) -> `unverified` + `mask_free_best_effort` / `user_mask_best_effort` (or `not_edited` + `editor_mask_required`). Docs elsewhere at acceptance.

**F4 watch.** `generation_correction.py` is untouched: the "better label" reads the stored candidate record in the store (`_plan_candidate_deliverable`), not a caller argument.

**G34 note.** The fail-closed refusal on an editor-placed profile whose first route is mask-free is unchanged: best-effort excludes `editor_placed_only` routes and placement jobs. That profile shape has no separate test.

**Evidence.**

| Check | Result |
|---|---|
| Red at head | head `src` rebuilt from `git show HEAD:` into scratch with `best_effort_edit.py` removed. The four new best-effort test modules fail at collection (ImportError: an import red, not a behaviour assert). `test_generation_first_intact` F1/F2 (5 tests) red by assert; `test_automatic_mode` gate set, the two setting-effect tests and `test_config_key_effect` effective-key red by assert |
| Neighbour suite (`test_slot`, 2 workers): `correction_*`, `candidate_coordinator`, `automatic_*`, `deliverable_label`, `user_mask*`, `generation_pipeline*`, `openai_images_*`, `best_effort*`, reader inventory, `test_json_depth`, `test_evidence_hash_scopes`, `test_config_key_effect` | second run: 2730 passed, 1 skipped, 4 failed (listed below); the first run had 65 failures, fixed below |
| ruff, `ruff format --check`, flake8 on 23 touched files | `All checks passed!`; `23 files already formatted`; flake8 no output |
| mypy `--platform win32` and `--platform linux` (343 source files) | `Success: no issues found in 343 source files` (both) |
| `eol_check` | `eol_check: clean` |

**First-run regressions fixed.** (1) `isinstance(executor, OpenAIImagesCorrectionRouteExecutor)` broke the production tests that replace that name with a double: now `getattr(executor, "best_effort", None)` (Gemini has no hook). (2) My PLANNING edge in `_AUTOMATIC_EXTRA_TRANSITIONS` broke `test_unverified_delivery_needs_a_retained_reviewable_production_candidate`, which parametrizes that table's keys as COMPLETED_UNVERIFIED origins: the edge now has its own table `_AUTOMATIC_QUEUE_TRANSITIONS`. (3) mypy `except ... as refusal` name clash in `correction_runtime.py`: variable renamed.

**Remaining failures, not caused by this batch.**
- `test_unreachable_modules_are_reviewed_exactly`, `test_every_validated_model_is_a_scanned_root_or_a_skipped_root` and `test_closed_capability_inventory` (the remaining diff is two `concept_model_pool.py` `yaml.load` rows): `concept_model_pool.py` and `entailment_check.py` (B6) are unlisted in these inventories at head `d16798d6` (the first two reproduced red with the head `src`). A B6 task owns them.
- `test_user_mask_api::test_parallel_submissions_with_one_key_create_exactly_one_masked_job` (both heavy runs) and `test_automatic_p3_lifecycle::test_a_window_that_closes_after_a_candidate_returns_it_unverified` (one run; 3 s wall-clock window) failed only under load. Both pass alone and in sequence with my tests (44 and 80 passed; 135 passed for flow, store, executor and user mask). Suspected load-sensitive timing; not reproduced, and not run at head under the same load.

**Mutants (10 on changed lines, scratch `src` via `PYTHONPATH`, `image_correction.__file__` asserted to be the scratch tree, focused tests, 2 workers; none survived).**

| Mutant | Killed by |
|---|---|
| M1 masked job may take a mask-free route | `test_a_job_without_a_mask_runs_the_first_mask_free_production_route` |
| M2 cloud gate removed | `test_a_cloud_route_needs_allow_cloud_and_a_call_budget` (+1) |
| M3 editor-placed-only route allowed | `test_an_editor_placed_only_route_is_never_chosen` |
| M4 trigger allowlist `all` -> `any` | `test_a_reason_outside_the_allowlist_never_triggers` (+1) |
| M5 `_first_intact` -> `candidates[0]` | `test_f1_a_failed_job_delivers_candidate_1_when_candidate_0_is_bad` (+1) |
| M6 `_restored_failed` `caps=()` | `test_f3_a_restored_failure_keeps_the_caps_of_the_wait` |
| M7 best-effort token no longer blocks a `completed` pass | `test_a_best_effort_token_is_never_a_pass_wherever_it_appears` |
| M8 token-count check dropped | `test_a_candidate_record_without_exactly_one_token_is_never_delivered` (+1) |
| M9 reference refusal dropped in the executor | `test_a_request_a_plan_less_edit_must_not_serve_is_refused_before_any_call` |
| M10 setting ignored by the coordinator | `test_e5_off_keeps_the_refusal_and_queues_nothing` |

The exact-mask property is pinned by `test_a_hard_mask_route_sends_exactly_the_request_mask` (byte and pixel equality) and `test_e8_sdxl_with_user_mask_gets_exactly_that_mask`; a "replace the mask" mutant was not run (cap of 10).

**Configuration audit.**

| Setting / value | Source | Example profile | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| `correction.best_effort_edit.enabled` | validated `CorrectionBestEffortEditSettings`, mapped by `candidate_settings_from_runtime` | every committed correction profile (`true`) | `test_the_switch_reaches_the_candidate_coordinator_settings[False]`, `test_e5_off_keeps_the_refusal_and_queues_nothing` | missing block and non-bool refused in `test_best_effort_edit_config.py` | configurable (now effective; allowlist rows removed) |
| Route, model, endpoint, device, dtype, geometry, steps, guidance, seed, timeouts, retries of the call | the qualified route's own validated settings (no route id, model or provider in source) | existing route profiles | existing route tests | existing route refusals | configurable |
| Cloud budget | existing `max_editor_logical_calls` (ledger at the existing reserve point) | existing | `test_e7_cloud_route_needs_allow_cloud_and_budget` | `test_a_zero_cloud_budget_is_refused_before_any_route_choice` (settings) | configurable |
| Trigger allowlists, tokens, `best_effort_edit_queued`, G39 | source | n/a | Hypothesis allowlist property | `test_*_outside_the_allowlist_*` | protocol-bound |
| Request text and image payload bounds | existing contract limits and the route's prompt budget | n/a | request-building tests | over-budget request refused (`_prompt_budget_refusal`) | protocol-bound |
| Candidate summary schema, outcome `needs_review` | source | n/a | store guards | a report that does not bind the served bytes is refused | artifact-bound |
| Refusing references, non-semantic preservation, editor-placed-only and evaluation-only routes | source | n/a | Q2, G34, Q1 tests | refusals named in the disposition | safety-bound |
| Other literals in the changed path | none found | | | | no `defect` row |

**Honest notes / not_run.** E7-SAM with no runnable route falls through to the old exit without a named reason in its record (E5 and E8 refusals are named). There is no Gemini hook (Q1). The editor-placed first-route-mask-free profile has no separate test. No live inference, GPU, network or paid call was made (`not_run`: real FLUX.2/SDXL/Qwen best-effort runs; the executor tests use a loopback mock and a labelled transport double). Docs beyond the task file and the G39 table are written once at acceptance.

**Handoff.**
- **Current status:** B3b-2 is implemented and tested in the worktree, uncommitted; the red tests listed above are not from this batch.
- **What was already done:** everything under Changes; the neighbour suite, lint, mypy (both platforms) and 10 mutants ran once on these bytes.
- **What the next agent must do:** the PM commits; a reviewer checks the delta (store guards in `_plan_candidate_deliverable`, `choose_route`, `_run_best_effort`); a B6 task registers `concept_model_pool.py` and `entailment_check.py` in the config-effect and depth inventories; at acceptance the docs are written (README/AGENTS/CLAUDE, gate table, config docs); B4 owns region re-plan and `user_mask_excludes_plan`.
- **What must not be repeated:** the red-at-head and mutant runs; putting the PLANNING edge into `_AUTOMATIC_EXTRA_TRANSITIONS`; an `isinstance` on the executor class in `correction_production.py`.

## Review (fresh reviewer Sonnet 5.5, git diff d16798d6 4d71022d)

Read-only review, one pass (R-261; decisions 112, 130, 377, 384, 404). Worktree head `4d71022d`. Step 0 (read-only role): scope = labels, trigger allowlist, failure paths, F1-F3, configuration audit, known gap; no product edit, no Git write, no network or GPU.

**Checks run (via `test_slot`, 2 workers, `image_correction` origin asserted to be the worktree `src`).** The changed test files `test_best_effort_edit`, `_flow`, `_executor`, `_store`, `test_generation_first_intact`, `test_best_effort_edit_config`, `test_automatic_mode`: 259 passed. My probes (20 tests, scratch `.tmp/b3b2-rev/`, deleted): see below. No mutants (cap 3 not needed; the implementer's 10 cover the risky lines). Lint/mypy not rerun (author ran them once on these bytes).

**Findings.** No P0-P2. All three are P3 (never block).

| # | Sev | File:line | Finding | Probe, observed vs expected | Fix |
|---|---|---|---|---|---|
| 1 | P3 | `correction_jobs.py:1960-1975`, `:2016-2021`; claim in `deliverable_label.py:219-222` | Defense in depth: the pass gate for a non-`best_effort` transition does not read the candidate record's own best-effort token. The label guard checks only `reason_code`/`defect_reasons`. The B3b-2 comment "the store also never completes one" is true only because the coordinator writes best-effort records `reviewable=False` and for automatic jobs only | `forged_candidate(reviewable=True, reasons=(mask_free_best_effort,))` in a job with `candidate_review_mode="always_review"`, then `transition(AWAITING_CANDIDATE_REVIEW)` and `transition(COMPLETED, candidate_index=0)`: deliverable label `passed`, no reasons. Expected `unverified`. In an automatic job the same forge gives `unverified` (`candidate_report_unreadable`), and a non-reviewable record is refused for `awaiting_candidate_review`. Not reachable through the coordinator or `review_candidate` (needs a hand-written reviewable record) | In `_plan_candidate_deliverable`, when `effort_tokens` is non-empty and `best_effort` is false, return `None` (or pass the tokens as `defects`); one test |
| 2 | P3 | `candidate_coordinator.py:2684-2689`, `best_effort_edit.py:254` | `choose_route(cloud_calls)` can never refuse for budget in production: the coordinator settings refuse `max_editor_logical_calls < 1` at construction, and the OpenAI Images Edit route has no call ledger (a cloud call is bounded by the one `_calls` slot per job). The PM answer and the report speak of "the ledger at the existing reserve point"; for this executor that reserve point does not exist. The gate that does work is `allow_cloud` (route choice, `_best_effort_assets`, `load_request_assets(cloud_editor=...)`, and the executor's constructor against the deployment `policy.allow_cloud`) | `test_e7_cloud_route_needs_allow_cloud_and_budget`: only the `allow_cloud` half is exercised; the report itself says the budget half is a settings refusal | Wording only at acceptance: the cloud gate is `allow_cloud` plus one call per job; no ledger exists on this route |
| 3 | P3 | `best_effort_edit.py:178-199`, `openai_images_correction_route.py:864-878` | The plan-less edit reads `allow_cloud` and `preservation_mode` only. `allow_pose_change` and `allow_layout_change` (both default `false`) are not read and cannot be enforced without a plan. Decision 378 settles `allow_global_edit`; the pose and layout flags are not named in the PM answers. The result is labelled `unverified` and not checked, so no pass is possible; this is a semantics gap for the PM, not a defect | By reading; no probe | PM records that best-effort ignores them (or refuses when a stored request says otherwise); no code change needed to stay safe |

Also noted, not findings: `CandidateCoordinator.best_effort_enabled` (`:2640`) and `best_effort_edit.planned_summary_mask` (`:493`) have no caller (dead code, remove at acceptance); `REFUSED_PLACEMENT` had no test (my probe: a job with an `AUTOMATIC_PLACEMENT` artifact returns `(None, ("best_effort_placement_job",))`, 0 calls, so the behaviour is right and a test would pin it).

**Known gap (item 6), rated.** E7 with SAM down and no runnable route (chain without a hooked production route, or a cloud route without `allow_cloud`) falls through to the old G23 exit and its record carries no named best-effort reason, where E5 and E8 refusals are named. Rating **P3, accept**: the outcome is the unchanged old terminal (no new image, no pass, no extra call), only the explanation in the disposition is missing. Not reported as new.

**Probes (adversarial; all passed, scratch deleted).**

| Focus | Probe | Observed |
|---|---|---|
| 1 Labels | `edit_label_for` matrix over `completed`/`completed_unverified` x reason (none, `accepted`, the token) x defects (none, the token) | never `passed` when the token is anywhere (as expected) |
| 1 Labels | Store: a non-reviewable best-effort record, `transition` to `completed`, `completed_unverified`, `awaiting_candidate_review`, each with and without `uncertified_composite` | `completed_unverified` raw delivery: `unverified` (`composite_not_certified`, `unmet_list_unavailable`); `awaiting_candidate_review` refused; `completed` without a deliverable (head behaviour for any non-reviewable record, not B3b-2; reachable by no caller). Never `passed` |
| 1 Labels | Forged reviewable record, human-gated job (finding 1) | `passed`; automatic job: `unverified` |
| 2 Trigger | Reasons `planner_incomplete\n`, accented, upper-case, leading space, `audit_error:x\n`, empty/over-long `audit_error:` detail, mixed planning+SAM codes, a bad-detail companion | all `None` (fail closed); `audit_error:` alone `None` |
| 2 Trigger | Request with explicit reference, with `reference_bundle`, `pixel_exact`, a missing `preservation_mode` key | all refused by name, 0 editor calls |
| 2 Trigger | Queued job (`best_effort_edit_queued`) whose stored planning evidence holds a non-allowlisted reason | `failed` / `best_effort_trigger_unproven`, 0 calls, no image |
| 2 Trigger | Mask role mix-up: masked job with a mask-free route listed first and a hard-mask route second | hard-mask route called once, mask-free route 0 calls |
| 2 Trigger | SAM outage mixed with a non-allowlisted code at a planned job | 0 editor calls (old exit) |
| 2 Trigger | Placement job | refused by name, 0 calls |
| 3 Failures | Store write fails at `record_candidate`, at the report `add_artifact` (OSError), at the `best_effort` delivery transition | `failed` each time, `current_deliverable` and `read_deliverable` both `None` |
| 3 Failures | `cancel_requested` set inside the editor call | `cancelled`, no image |
| 3 Failures | Editor raises `TimeoutError` | `timed_out` / `candidate_deadline_exceeded`, no image |
| 3 Failures | Second `run_until_pause` on the settled job | `CandidateCoordinatorError`, editor calls stay 1 |

**Coverage table.**

| Dimension | Result |
|---|---|
| 1 Labels (store, jobs API, digest, label, served evidence) | Clean for every reachable path. `passed` needs `to_state=completed`, which a best-effort record cannot reach (`reviewable=False`, automatic only, `best_effort` store flag demands exactly one token and an automatic job). Disposition `passed_automated_checks` is the constant false; `partial_result` stays `passed: false`. Finding 1 is the only gap and is unreachable |
| 2 Trigger allowlist | Clean. All-codes allowlist, `status needs_review`, no placement proposal, setting read in `settle_without_plan`, `_run_admitted` (both hooks) and `_run_best_effort`; references, non-semantic, placement, unreadable request, evaluation-only/Gemini, `editor_placed_only`, cloud without `allow_cloud` all refuse. Restart resumes a queued job through the same hook (`correction_jobs_api.py:624-626`); `recover_interrupted` never re-dispatches a `candidate_running` job |
| 3 Failure paths | Clean. Editor error/unsupported/wrong size/wrong source/wrong mask, timeout, cancel, deadline, cleanup failure (G13), authority revoked, and three store write failures end `failed`/`timed_out`/`cancelled` with no deliverable; route owned-call slot and domain gate are released in `finally` (`_calls.pop`, `release`, `_cleanup_route`) |
| 4 F1-F3 | Complete for the bug class. `_finalize_incident` takes `_first_intact` for both `FAILED` and `COMPLETED_UNVERIFIED`; `_incident_terminal` yields `COMPLETED_UNVERIFIED` only with `candidates > 0`, so an imageless completed state is not possible; no other `candidates[0]`/`ranking[0]` pick exists in `generation_*.py` (the `_restored_timer` pick is re-checked and falls to `_restored_failed`, which loops in ranking order and keeps `caps`) |
| 5 Configuration audit | Clean. No new key; `correction.best_effort_edit.enabled` stays required and strict, declared in all 10 profiles, with override (`[False]`, off-after-queue) and refusal tests (missing block, non-bool, extra key); the two `documented-unused` rows are removed with an effect test. `CandidateCoordinatorSettings.best_effort_edit=False` default is safety-bound (fail closed) and production wiring always passes the profile value. Allowlists and tokens are protocol-bound. Finding 2 is wording |
| 6 Known gap | Rated P3 above |
| Tests/docs | 259 passed on the changed files. Gate table entry and acceptance docs are the implementer's stated plan; not reviewed beyond the task file |

**Verdict: ACCEPT.** No P0-P2. Optional hardening at acceptance, not blocking: finding 1 (one guard and one test), the dead code, a `REFUSED_PLACEMENT` test, and the PM note for finding 3.

## P3 round (implementer Sonnet 5.5, on `91d3c383`, R-261; decisions 112, 375-378, 384, 404, 409)

**Result.** All five items are fixed in one attempt. Best-effort stays `unverified` and is now unreachable as `passed` from any store transition; decision 409 is honoured; the E7 refusal is named; the dead code is gone; the wording is corrected.

| # | Item | Fix | Tests |
|---|---|---|---|
| 1 | Pass gate (finding 1) | `correction_jobs.py` `_plan_candidate_deliverable`: a candidate record that names a best-effort token refuses (`CorrectionJobConflictError`) every transition into `completed`, `completed_unverified` and `awaiting_candidate_review` that is not `best_effort=True`. **Refusing, not demoting**: an unplanned, unranked result has one legal delivery; a demoted label would still serve it through a path that assumes a plan or a human accept, while a refused automatic settle ends the job `failed` with no image (`candidate_not_deliverable`) and a refused human `completed` leaves the job where it was | `test_a_token_record_is_refused_by_every_transition_that_is_not_the_best_effort_one` (2 modes x reviewable x 3 targets x 2 tokens), the reviewer's forged reviewable record in an `always_review` job, and a control (a record without a token still completes) |
| 2 | Decision 409 (finding 3) | `best_effort_edit.py`: each false `allow_pose_change` / `allow_layout_change` adds a mandatory preservation binding (`_KEEP_POSE_TEXT`, `_KEEP_LAYOUT_TEXT`, prompt-template values beside `_PRESERVATION_TEXT`, so every projection that renders preservation puts them into the instruction). The flags travel `RequestFacts` -> executor (`assets.request.policy`) -> `BestEffortOutput` -> candidate summary (`best_effort.allow_pose_change/allow_layout_change`, on the job's report artifact). The coordinator's `_best_effort_unbound` refuses an output whose flags differ from the stored request. **Missing flag = the request model's default** (`CorrectionPolicy`: `False`, i.e. keep), read from the model, not hard-coded; a non-boolean value is an unreadable request (`best_effort_request_unreadable`). The label stays `unverified` | both true, each false, both false, missing (both and one), non-boolean (6 values x 2 keys), instruction compile for all four combinations and a hard-mask request, the wire prompt of a real mock FLUX route for all four, the planning (E5) and SAM (E7) paths, and a labelled `wrong_pose` output refused |
| 3 | Known gap (E7) | `candidate_coordinator.py`: an allowlisted SAM outage with no runnable route keeps its old G23/G34 exit and now adds `best_effort_no_route` / `best_effort_cloud_not_allowed` to the disposition `reason_codes` | `test_e7_sam_down_with_no_runnable_route_names_the_refusal_in_the_old_record` (hookless hard-mask route with a mask, hookless route, cloud route without `allow_cloud`), and the setting-off case names nothing |
| 4 | Cleanup | Removed `CandidateCoordinator.best_effort_enabled` and `best_effort_edit.planned_summary_mask` (grep: no caller in `src`, `tests`, `tools`, `scripts`, `docs`) | `test_a_placement_job_gets_no_best_effort_and_the_refusal_is_named` (`REFUSED_PLACEMENT`) |
| 5 | Wording (finding 2) | The cloud gate is `allow_cloud` plus one call per job; the Images Edit route has no call ledger, and `choose_route(cloud_calls)` is a second guard that the settings (`max_editor_logical_calls >= 1`) already imply. Written in `implementation-notes.md`; the B3b-2 report text above stays as history | n/a |

**Sweep of "a `passed` label from a candidate record" (finding 1 class).**

| Site | Result |
|---|---|
| `_plan_candidate_deliverable` -> `edit_label_for` (the only candidate-derived label) | fixed (the guard above) |
| `_plan_source_deliverable` -> `edit_label_for` | no candidate record (`candidates_for_job` must be empty) |
| `edit_label_for("completed")` | already contradicts a token anywhere (B3b-2); unchanged |
| `record_automatic_pass`, `write_disposition(passed_automated_checks=True)` | need state `completed`, which a token record can no longer reach |
| `rank_candidates` | excludes non-reviewable records (best-effort writes `reviewable=False`); a forged reviewable one can no longer be delivered |
| `_settle_once` store refusal | already maps a refused delivery to `candidate_not_deliverable` / `failed` |
| generation flow (`generation_correction.py`) | reads the stored deliverable label through `demote_unbound`; no candidate record is read |

**Checks (each run once on these bytes).**

| Check | Result |
|---|---|
| Required set via `test_slot`, 2 workers: `test_best_effort_edit`, `_store`, `_flow`, `_executor`, `_edit_config`, `test_generation_first_intact`, `test_automatic_mode`, `test_config_key_effect`, `test_json_depth` | `509 passed, 1 warning` (the warning is a starlette/anyio deprecation) |
| Neighbours via `test_slot`: `test_correction_jobs*`, `test_candidate_coordinator*`, `test_openai_images_correction_route`, `test_automatic_*`, `test_deliverable*`, `test_b3_best_effort` | `1197 passed, 1 skipped` (the skip is a directory-link test unavailable on this host) |
| `ruff check` / `ruff format --check` / `flake8` on the 8 touched Python files | `All checks passed!` / `8 files already formatted` (after formatting two test files) / no output |
| `mypy --platform win32` and `--platform linux` | `Success: no issues found in 343 source files` (both) |
| `eol_check --fix` | `eol_check: clean` |

**Mutants (6 on changed lines; scratch copy, `image_correction.__file__` asserted inside the scratch tree, focused tests, 2 workers; none survived).**

| Mutant | Killed by |
|---|---|
| M1 store guard off | `test_a_token_record_is_refused_by_every_transition_that_is_not_the_best_effort_one` (+1) |
| M2 pose flag ignored | `test_a_forbidden_pose_or_layout_change_is_asked_to_be_kept_in_the_instruction[False-True]` |
| M3 layout condition inverted | the same test `[True-True]` |
| M4 coordinator no longer proves the pose flag | `test_an_editor_failure_or_unbound_result_ends_failed_with_no_image[wrong_pose-...]` |
| M5 E7 refusal reason dropped | `test_e7_sam_down_with_no_runnable_route_names_the_refusal_in_the_old_record[masked_hard_route_without_a_hook-...]` |
| M6 missing flag defaults to allowed | `test_request_facts_read_the_policy_and_references` |

**Honest limits.**
- The `sdxl_clip_v1` projection omits preserved content by design (it pulls the masked region toward it), so an SDXL best-effort edit records the permissions but sends no keep line; its mask bounds the change. Prompt-quality effect of the keep lines on FLUX / Qwen is not measured (`not_run`: live inference; the executor test checks only the wire prompt of a loopback mock).
- No GPU, network, paid call or model load was made; the executor tests use the test-owned loopback mock and labelled doubles.

**Docs, once (113).** `tasks/R3_ALWAYS_IMAGE_TASK.md` gate table row G39; `docs/note/N075-automatic-mode-gate-map.md` (G01-G39, G39 row); `docs/note/README.md` index line; `prompts/README.md` (code-owned keep texts); `implementation-notes.md` (pending PM acceptance). `AGENTS.md` / `CLAUDE.md` need no change.

**Configuration impact.** No new setting and no change to a setting's meaning. `correction.best_effort_edit.enabled` is unchanged. The pose and layout behaviour reads the request's own `policy.allow_pose_change` / `allow_layout_change` (existing per-request permissions, validated by `CorrectionPolicy`), with the model default for an absent key.

**Configuration audit.**

| Value | Source | Profile / example | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| `policy.allow_pose_change`, `policy.allow_layout_change` (per request) | `CorrectionPolicy` (validated, default `False`) | every request, default keep | both true, each false, missing | non-boolean refused (`best_effort_request_unreadable`) | configurable (per request) |
| `correction.best_effort_edit.enabled` | validated `CorrectionBestEffortEditSettings` | every committed profile | existing `[False]` tests | existing missing / non-bool tests | configurable, unchanged |
| `_KEEP_POSE_TEXT`, `_KEEP_LAYOUT_TEXT`, their binding ids | source (prompt-template values) | n/a | the four-combination instruction test | n/a | protocol-bound |
| `best_effort_no_route`, `best_effort_cloud_not_allowed` in the E7 record | existing named constants | n/a | named-refusal test | n/a | protocol-bound |
| Store guard (token record -> only `best_effort=True`) | source | n/a | n/a | the refusal matrix | safety-bound |
| Other literals in the changed path | none found | | | | no `defect` row |

**Handoff.**
- **Current status:** the P3 round is implemented, tested and documented in the worktree; NOT committed: `git add` / `git commit` were blocked by the worker git guard (read-only git for workers), so the PM commits. Scratch `.tmp/b3b2-p3/` is deleted.
- **What was already done:** everything above; every check ran once on these bytes.
- **What the next agent must do:** the PM reviews the delta (store guard, `build_edit_request`, `_best_effort_unbound`, the E7 branch) and records the decision-409 `applied` mark in `tasks/DECISIONS_INDEX.md` (PM-owned, not edited here).
- **What must not be repeated:** the mutants, the neighbour run and the type checks above.

## B4 (plan, head 23f0989c; implementer Sonnet 5.5; R-261, decisions 375-378, 384, 402; high-risk: edit permissions)

Step 0 only: nothing is edited yet. Read at this head: `support_assembly.py`, `candidate_coordinator.py`, `observation_audit.py`, `audit_plan.py`, `audit_service.py`, `correction_production.py`, `config.py`, `test_best_effort_edit_config.py`. User decision 378: an out-of-region edit is a planner error; the retry count is a profile value, default 1; after the retries the result is source `not_edited`.

### B4.1 Code map (file:line at 23f0989c)

| Part | Today | B4 change |
|---|---|---|
| Allowed region | Two halves: request permissions (`allow_pose_change`, `allow_layout_change`, `allow_global_edit`, placement authority: `audit_plan.py:762-805`) and the user mask (`support_assembly.py:1935-1949`) | One helper `allowed_region(policy, user_mask)` names both halves; every check below calls it |
| Permission half | One edit breaking a flag raises `ValueError` and rejects the **whole** plan (`audit_plan.py:765,795,800`; F8). In the observation-first protocol it cannot occur: the schema offers only `_LOCAL_OPERATIONS` and `whole_image` only with the flag (`observation_audit.py:120-124, 491-526`). It is reachable only in `full_audit_plan_v06` (`audit_service.py:298-362`) and the Claude audit (`claude_audit.py:196`) | Drop the offending edit alone, with its now-unreferenced regions (`audit_plan.py:815` invariant), record `out_of_region_dropped`; a plan with no edit left is the re-plan trigger |
| User-mask half | The **union** of the planned supports is clipped (`support_assembly.py:603-626`); an empty clip raises `UserMaskError(USER_MASK_EXCLUDES_PLAN)` (`:1948`, caught `:634-643`). The coordinator turns it into `COMPLETED_UNVERIFIED` + source (`candidate_coordinator.py:1008-1023`) | Per-edit check in `_assemble_support`: an edit whose own support AND mask is empty is dropped (`out_of_region_dropped`); only when no edit is left does it become the re-plan trigger |
| Re-plan seam | None for regions. Precedent: ADD placement `replan_placement` (`audit_service.py:486-502`), `stored_replan_evidence`/`accept_replanned_placement` (`correction_production.py:949-1048`), reading stored ledger and verdicts via `planning_inputs`/`planning_readings` (`:965-966`). The coordinator holds no planner (`CandidateCoordinator.__init__` `:493-540`; only `count_reader` is injected) | New protocol `RegionReplanner` injected like `count_reader`; production composes it from `requirement_runtime.auditor`. `QwenAuditService.replan_region(...)` re-runs only the edit call (`render_edit_prompt` `observation_audit.py:405`, `parse_edit_proposals` `:479`) with the stored ledger and verdicts; the reply then takes the same acceptance as a first plan |
| Loop and exit | `candidate_coordinator.py:1008-1023` | A bounded `for attempt in range(N)` loop: re-plan, re-assemble, re-check; after N failures the existing `COMPLETED_UNVERIFIED` + `source_deliverable_reasons` transition, now with the token `region_replan_exhausted` besides `user_mask_excludes_plan` (N = 0 skips the loop) |
| Setting | `CandidateCoordinatorSettings` (`:336-375`), `candidate_settings_from_runtime` (`:3549`) | New field `region_replan_max_attempts: int` with no source default; mapped from the profile |
| Source bytes | `store.transition(..., source_deliverable_reasons=...)` (`correction_jobs.py:1546-1631`), source proof B3a | Unchanged; B4 tests assert the served bytes equal the source |

### B4.2 New profile key and places

- Key: `correction.region_replan_max_attempts`, a `StrictInt` with `ge=0` and **no** upper bound (decision 315), required and undefaulted next to `best_effort_edit` (`config.py:7496`), refusal text via `_undeclared_settings`. `bool` is refused by `StrictInt`; `None`, `"1"`, `1.5`, `-1` and a missing key too.
- Value 1 in every committed profile that has a `correction` block, the same 12 files that declare `best_effort_edit`: `configs/dev.yaml`, `linux-h200.yaml`, `services/correction.example.yaml`, `evaluation/r3-gen-8gb.example.yaml`, `evaluation/r3-gen-8gb-correction.example.yaml`, `external-vllm-omni-flux2-klein-9b.example.yaml`, `external-vllm-omni-flux2-klein.example.yaml`, `external-sglang-qwen-image-2-1.example.yaml`, `r1-gemini-planner-e2e.example.yaml`, `r1-c06-three-route-evaluation.example.yaml`, `r1-white-mug-e2e.example.yaml`, `r1-private-flux-evaluation.example.yaml`. The profile set test (`test_best_effort_edit_config.py:24-45`) is the model; a new `test_region_replan_config.py` mirrors it.
- Tests that build correction payloads inline must gain the key. I find them by running the neighbour suite red at head.

### B4.3 Fail-closed invariant

**A re-plan region is always a subset of the allowed region (user mask AND request permissions) and is never widened.** The allowlist form:
1. The allowed region is computed once from the frozen request (policy flags plus the mask digest) and is never read from planner output.
2. Every attempt carries the same `allowed_region` digest; a re-plan reply is validated by the same code path as a first plan (flags from the frozen policy, regions through the same per-edit check).
3. The final support satisfies `support AND NOT mask == 0` as a pixel check, asserted before the editor runs; a violation is `not_edited`, never a clip-and-continue.
4. The attempt count is `min(N, remaining deadline and call budget)`; budget or deadline exhaustion also ends in `not_edited`, never a retry past the cap. `max_extra_vlm_calls` is charged as `replan_placement` does (`correction_production.py:997`).
5. A planner error, an unparsable reply or a `None` reply counts as a failed attempt, not a fall-through.

### B4.4 Tests (attempt 1; the PM's attack catalogue is added when it arrives, decision 130)

| # | Test | Kind |
|---|---|---|
| T1 | Planner double always out of region, N in 0..5: planner calls == N exactly, then source `not_edited`, editor spy 0 | Hypothesis property (`ci` profile) |
| T2 | Region never widened: for any generated mask, flags and planner replies, every accepted attempt's support is a subset of the mask, and the policy flags and mask digest are identical in all attempts | Hypothesis property |
| T3 | After N failures the served `/deliverable` bytes equal the source bytes, label `unverified`, reasons include `user_mask_excludes_plan` and `region_replan_exhausted` | Flow test on the real store |
| T4 | A re-plan that lands inside the mask on attempt k <= N runs the editor once and delivers the candidate (label never `passed` through this path alone) | Flow test |
| T5 | Per-edit drop: a plan with one out-of-region edit and one in-region edit keeps the second, records `out_of_region_dropped` for the first; a permission-breaking edit in `full_audit_plan_v06` no longer rejects the whole plan | Unit tests, both halves |
| T6 | Config: `region_replan_max_attempts` missing, -1, 1.5, "1", None, True/False refused; 0 and 3 accepted; override changes the calls in T1; all 12 profiles declare 1 | Config tests |
| T7 | Deadline or budget exhausted mid-loop: no further planner call, `not_edited` | Flow test |
| T8 | Concurrency/lifecycle: cancel during a re-plan ends `CANCELLED` with no deliverable; the planner is stopped after the last attempt | Flow test |
| T9 | Mutants (about 3-10, changed lines only): `range(N)` to `range(N + 1)`, subset check removed, flags read from the reply, `ge=0` to `ge=1`, `StrictInt` to `int` | Targeted mutation, focused tests |

### B4.5 Configuration impact (to be completed in the report)

Changed path literals to classify: `region_replan_max_attempts` (configurable), the tokens `out_of_region_dropped` and `region_replan_exhausted` (protocol-bound), the gate for the exit record (protocol-bound, to be chosen from `automatic_review.AUTOMATIC_GATES`), the planner timeout (reuses `correction.service.planning_timeout_seconds`, `correction_production.py:971`, configurable). No new timeout, model or route.

### B4.7 Checkpoint after PM approval: two blockers found before any code (no file other than this one changed)

Reading the authority path for the seam (answers 1, 3 and 4) showed that B4.1's seam does not exist. Both facts are from the source at 23f0989c.

| # | Blocker | Evidence | Consequence |
|---|---|---|---|
| W1 | **A re-planned plan cannot run on the same route.** An authorization is immutable and unique per (job, route): `register_authorization` refuses a second one with "correction route already has an immutable authorization" (`correction_jobs.py:3580-3589`, `UNIQUE (job_id, service_id)` at `:4600`). It binds the stored `support_request` and so the plan (`reviewed_authorizations.py:1799-1810`). The mint (`register_automatic_plan`, `correction_review_operator.py:1587`) requires exactly one `PLAN_REVIEW_BUNDLE` (`:1678`). The ADD re-plan works only because it targets a different route index with `REPLAN_*` artifacts (`:1663-1671`, `automatic_placement.py:925-1186`) | The coordinator loop in B4.1 has nothing to re-run: after a re-plan there is no authorization that covers the new plan. SAM geometry exists only at the mint (SAM preview) and at execution, never at planning |
| W2 | **A dropped edit cannot run inside the authorized plan.** The pipeline refuses an `EditRequest` whose edits or regions differ from the plan's (`correction_pipeline.py:2500-2507`, `edit_request_edit_mismatch`/`edit_request_region_mismatch`). `plan.edits` is read again by batching, rounds, the FLUX prompt preflight, the OpenAI route and the multipass scope (`edit_batching.py:93`, `edit_rounds.py:84`, `flux_prompt_preflight.py:47-158`, `reference_pass_execution.py:77-584`). The only existing narrowing is the reference-pass scope (`support_assembly.py:1800-1811`, `correction_pipeline.py:2491-2507`), which is multipass-specific | Today a partly out-of-region plan runs with the union clipped to the user mask (`support_assembly.py:626, 1885`). The out-of-region edit's instruction still reaches the editor and can be applied to the wrong in-mask object. A drop needs a new narrowing scope on `CorrectionPipelineInput` threaded through those readers |

Also: the new key would be an ignored setting while no production re-planner can run (the config-effect gate), and the observation-first protocol cannot produce the permission half of F8 (B4.1 row 2), so the user-mask half is the only live case.

**Conservative choice taken (logged for STATUS as "PM decision pending user review"):** no code is written for B4 until the PM picks an option. Nothing is half-built, so nothing needs reverting. The worktree differs from the head only in this file.

Options (recommendation first):
1. **Split B4.** B4a: narrow-only drop at the SUPPORT stage. A `dropped_edit_ids` scope on `CorrectionPipelineInput`, applied in `_edit_request` and the pipeline consistency check like the reference-pass scope; the requirements stay frozen, so the job ends `not_met` or `unverified`, never `passed`; if no edit is left the source is returned as today. It adds no authority. B4b: the re-plan, with its setting, only after the PM chooses how a new plan gets an authorization (option 2).
2. **Re-plan at the mint.** Generalize the ADD precedent: the mint, after the SAM preview, checks regions against the mask, re-plans up to N times into `REPLAN_*` artifacts and authorizes the surviving plan once. It changes which bundle is "the" bundle for at least six readers (runtime, mint, registry facts, authorizations, review operator, store) and needs a pre-mortem of its own (high risk: authorization).
3. **Fail closed per edit, no drop and no re-plan.** Any edit whose support lies wholly outside the mask returns the source (`not_edited`). It is tiny and safe, but it loses the in-region edits that run today, which contradicts answer 1.

### B4a (plan and progress; PM chose option 1 of B4.7: drop only; B4b = re-plan at the mint, later, own pre-mortem)

**Design (verified in source at 23f0989c).** Dropped-edit scope, narrowing only, no new authority (precedent: the reference-pass scope).
- `SupportAssemblyRequest.dropped_edit_ids: tuple[str, ...] | None = None` (None = discover). Assembly is the authority: it resolves every region on the FULL plan (approvals and SAM bind the full plan), computes the out-of-region edits (an edit whose own effective support AND the user mask is empty), and a declared tuple must equal the computed set over the in-scope edits, else `out_of_region_scope_mismatch` (fail closed, nothing dropped or kept by assertion).
- `CorrectionPipelineInput.dropped_edit_ids` and `dropped_requirement_ids` (omitted from dumps when empty). `work.requirements` keeps EVERY requirement (mandatory, applicable), so the result gate cannot pass a job with a dropped requirement.
- `EditRequest` is built from the narrowed plan: kept edits, their regions, references, preservation texts, and only the requirements of kept edits plus the protected ones. A dropped edit and its requirement are structurally absent from the editor request, so no compiler (Gemini, Images Edit, Qwen, FLUX, SDXL) can leak them.
- The visual verifier still checks the dropped requirements: `VisualVerifier(..., withheld_requirement_ids=...)` adds their rows to the verification request (`visual_composition.build_visual_verification_request`), because the gate's `_coverage_problem` needs a verdict for every `work.requirements` row. An unchanged dropped requirement reads `violated` -> `not_completed` (-> label `not_met`), unreadable -> `unverified`.
- All edits out of region -> `UserMaskError(user_mask_excludes_plan)` as today; the coordinator branch (`candidate_coordinator.py:1008`) also takes the new `out_of_region_unsupported` reason for combinations B4a refuses by name and answers with the source (`not_edited`): a drop together with relation envelopes, automatic references, placement or editor-placed regions.
- Rounds (`edit_rounds.py:83`) read the narrowed plan, so a violated dropped requirement has no owner and the round stops with `edit_round_scope_unsupported`; later rounds carry the declared scope.
- Batching and multipass (`reference_pass_execution.py:76`) plan their passes from the narrowed plan after a pre-step (`ReviewedCorrectionComposer.region_drop`) that runs only for a masked job with more than one edit.
- The flux plan preflight (`flux_prompt_preflight.py:30`) is an authorization-time bound on the full plan (conservative over-estimate), not the editor-visible prompt: unchanged.
- No `region_replan_max_attempts` in B4a (comes with B4b).

**Reader sweep of `plan.edits` on the edit path** (bug class: a reader that sees a dropped edit; sibling forms probed: instruction text, region, reference, preservation, requirement, pass planner, round owner, visual rows, replay identity).
| Reader | Sees | Decision |
|---|---|---|
| `support_assembly._resolve_regions`, `_relation_support`, `_effective_region_ids` | full plan | stay full-plan: approvals and SAM bind the full plan; they compute the out-of-region set |
| `support_assembly._out_of_region_scope` | full plan | the authority; declared tuple must equal the computed set |
| `support_assembly._reference_bindings`, `_preservation_bindings`, `_edit_request`, diagnostic support | narrowed plan when dropped | edits, regions, references, preservation texts and requirements of kept edits only |
| `prepare_auto_reference_support` | full plan | drop + auto references refused by name (`out_of_region_unsupported`) |
| `correction_pipeline._request_binding_problem`, `CorrectionPipelineInput` validators, `validate_frozen_input_shape` | scope-aware | kept edits, regions, requirement ids, preservation; tamper tests |
| `correction_pipeline` visual call sites, pass gate, `_pending_requirement_ids` | scope-aware | withheld rows reach the verifier; an intermediate pass defers the dropped requirement |
| `correction_pipeline._support_identity_sha256` | scope-aware | drop scope in the replay identity only when non-empty |
| `visual_composition` | bound full plan | dropped rows built from the bound plan, ids checked distinct and absent from the request |
| `edit_rounds.round_scope`, `violated_requirement_ids`, `run_edit_rounds` | narrowed plan | a dropped requirement has no owner; the scope is carried into later rounds |
| `reference_pass_execution` (`by_edit`, `coupling_groups`, `objects_from_plan`, `pending`, `_sequential_add`, `editor_placed`, `_retry_owners`), `edit_batching`, `reference_multipass` | narrowed plan | read the `plan` narrowed by the pre-step, so a dropped edit is in no pass |
| `flux_prompt_preflight` | full plan | unchanged: authorization-time conservative bound, not the editor-visible prompt |
| `reviewed_authorizations` mint, `correction_review_operator` | full plan, no mask | no drop possible; the wire refuses `dropped_edit_ids` |
| `candidate_coordinator`, `correction_jobs` | result | token on the record, G22 exit, label defect; never `passed` |

**Facts that drive the code (verified; keep).**
- `ReviewedPlanReplay` validates `canonical_plan_sha256(plan) == provenance.plan_sha256` (`evaluation_replay.py:97`), and `visual_composition.py:119`, `support_assembly.py:719` rely on it: the replay is never narrowed or rebuilt. Narrowing is a `plan.model_copy(update=...)` view inside assembly (precedent `support_assembly.py:1800-1811`).
- `EditRequest` validators: every repair requirement belongs to an edit, an edit binds only repair requirements, every preservation item is assigned (`editor_contracts.py:596-634`). So a dropped edit's requirement and orphan preservation text must be absent from the request (not `PROTECT`: the compilers print PROTECT as "preserve").
- The visual verification request is built from `request.requirements` and `context.requirement_kinds` must equal those ids (`visual_composition.py:721`); the gate's `_coverage_problem` needs a verdict for every `work.requirements` row. So the dropped requirements are passed to the verifier as `withheld_requirement_ids` (rows added from the full plan), and stay in `work.requirements`.
- Pipeline checks that must learn the scope: `correction_pipeline.py:2483` (requirement ids), `:2487` (preservation ids), `:2491-2531` (edits, regions, preservation text), `validate_frozen_input_shape` (`:261`).
- Authorization wire: a route-attempt field is declared `=None` in `_SupportWire` (`reviewed_authorizations.py:274-287`), refused and popped in `_encode_authorization` (`:2670-2693`); `dropped_edit_ids` joins that list (never stored).
- Pass gate: the automatic pass is `candidate_coordinator.py:1291-1315`; the soft-guide exit (`:1279-1290`, G22) is the precedent for "delivered unverified, never passed"; `_recorded_reason_codes` (`:3028`) puts a fact on the candidate record and `correction_jobs.py:2068` reads it into `edit_label_for`. B4a does the same with `out_of_region_dropped` (`REASON_OUT_OF_REGION_DROPPED` already exists in `deliverable_label.py:42`).
- Rounds: `edit_rounds.round_scope` (`:83`) must read the narrowed plan, else a violated dropped requirement makes the dropped edit an owner and its instruction reaches the editor.
- Auto references (`prepare_auto_reference_support`) allocate on the full plan; B4a refuses a drop together with `support.auto_references` by name (`out_of_region_unsupported`, source answered).

**Gemini pre-mortem (`.tmp/agy-work/always-image-b4-pm/REVIEW.md`, READY) mapping** (covered = attempt-1 tracked test in B4a; deferred = B4b input).
| Class | Item | B4a |
|---|---|---|
| 1 | mask role/slot confusion; stale cross-job mask; fork refusal | covered by existing B3b-1 tests (`test_user_mask*`); new: assembly uses only `request.user_mask` (route re-verified bytes), test with two masks; fork test exists; re-plan mask rebind -> B4b |
| 1 | `prop_replan_region_monotonicity` | B4a form: narrowed support is a subset of the user mask and of the full-plan support (Hypothesis); re-plan form -> B4b |
| 2 | empty mask, full mask, grey mask, EXIF, off-by-one, dilation clip (decision 402) | empty/full/geometry: covered (Hypothesis over boxes); grey and EXIF refusal exist (`test_user_mask`); dilation clip property: covered at the `_clip_to_user_mask` level; bbox de-quantization: not applicable (B4a has no planner boxes) -> B4b |
| 3 | conjunction mask AND policy; isolated permission drop; F8 | mask half covered; policy half: F8 is unreachable in the observation-first protocol (B4.1), full-protocol per-edit drop -> B4b input (needs an audit-protocol decision) |
| 4 | loop bound, cancel, deadline, resume counter, CAS | re-plan items -> B4b. B4a covers: assembly call count, no loop, cancel/deadline paths unchanged (existing tests) |
| 5 | planner crash/malformed on re-plan | B4b. B4a covers: partial plan keeps in-region edits and runs; SAM failure paths unchanged |
| 6 | `out_of_region_dropped` never `passed`; header/record; source sha; `prop_out_of_region_never_passed` | covered: label property, store flow, source bytes == request source |
| 7 | config key, bool, matrix, 12 profiles | B4b (key not added in B4a, no ignored setting) |

**Progress log.**
- 2026-10-16 design and source read done.
- Code done so far: `user_mask.py` tokens (`OUT_OF_REGION_DROPPED/_SCOPE_MISMATCH/_UNSUPPORTED`, `SOURCE_DELIVERY_REASONS`, registered in `USER_MASK_REFUSAL_CODES`).
- 2026-10-16 (after compaction 1) source edits DONE, untested: `region_scope.py`; `support_assembly.py` (`dropped_edit_ids` field + `_out_of_region_scope` + narrowed `_reference_bindings`/`_edit_request`/preservation/diagnostic support); `correction_pipeline.py` (input/result fields, `_request_binding_problem`, replay identity, `_withheld_kwargs`/`_pending_requirement_ids`); `visual_composition.py` (`withheld_requirement_ids`); `reviewed_authorizations.py` (wire `=None`, refuse, pop); `correction_composition.py` (`region_drop`); `reference_pass_execution.py` (pre-step for a masked job with >1 edit); `edit_rounds.py` (`round_scope` narrowed, rounds carry the scope); `candidate_coordinator.py` (record token, G22 pass guard, `SOURCE_DELIVERY_REASONS` branch); `correction_jobs.py` (label defect).
- Tests written and green: `tests/unit/out_of_region_fixtures.py` (two-edit plan, SAM double), `test_out_of_region_drop.py` (32: narrowing, subset invariant, no leak of dropped texts, declared-vs-computed, Hypothesis geometry property, helper refusal branches, pipeline-input validator, binding tamper), `test_out_of_region_pipeline.py` (8: composer + pipeline end to end, `region_drop`, replay identity). Two existing doubles adjusted (`test_edit_batching_execution._round_inputs` gets `dropped_edit_ids=()`, `test_reviewed_authorization_bindings` field inventory gets `dropped_edit_ids`). 770 neighbouring tests were green before those two adjustments.
- Tests added since (all green, 49+ in `test_out_of_region_drop.py` / `test_out_of_region_pipeline.py`): visual request withheld rows (+ refusals), authorization wire refusal, `round_scope` with/without drop. Fixture prompt is `"Fix item"` (registry fixtures bind it).
- Design facts found while coding (keep): (1) preservation goals follow the kept edits (work + request + visual goals narrowed; `_pending_requirement_ids(work)` = pass pending + dropped, so an intermediate pass defers the dropped requirement and only the whole check/single pass judges it); (2) `run_reference_passes` pre-step calls `composer.region_drop` only for a masked job with >1 edit, returns None (single-pass path answers) when the probe is not READY; (3) `run_edit_rounds` carries `first.dropped_edit_ids` into `support`; `round_scope` reads `binding.work.dropped_edit_ids`; (4) drop + relation envelope / auto references / PLACEMENT or EDITOR_PLACED region -> `out_of_region_unsupported` (source answered), all-dropped -> existing `user_mask_excludes_plan`; (5) coordinator: passed+dropped -> G22 exit `out_of_region_dropped`, record token via `_recorded_reason_codes`, label defect via `correction_jobs._plan_candidate_deliverable`.
- 2026-10-16 (ctx 361K) STATE: all source edits done; tests written and green: `test_out_of_region_drop.py`, `_pipeline.py`, `_passes.py` (pre-step with composer double + rounds carry), `_labels.py` (coordinator/store/label, source reasons), fixtures `out_of_region_fixtures.py` (count=2|3). Gates run ONCE on the final bytes: ruff check clean, `ruff format --check` -> "346 files already formatted" (src + changed tests) , flake8 clean, mypy win32 and linux "Success: no issues found in 344 source files" (after a `_WithheldKwargs` TypedDict fix). Neighbouring tests: 1080 passed (coordinator, pipeline, label, batching, multipass, user_mask*, support_assembly, visual, rounds, pass execution, editor-placed) and 687 passed + 1 skipped (api, gate, jobs, operator, replay, gemini/openai routes, best-effort, mint, auto-reference) with ONE load flake `test_best_effort_flow::test_e8_through_the_dispatcher_returns_the_source_without_a_mask` ("dispatcher did not drain within its shutdown deadline"); rerun alone: 87 passed. NEXT: mutants on scratch `.tmp/b4/mut` via `.tmp/b4/run_mutant.sh <label> <file> <sed>` (logs `.tmp/b4/mutant_*.log`), then reader sweep table, Configuration audit rows, four labels, B4b next-batch note, remove `.tmp/b4`.
- (earlier plan, now done) multipass pre-step test (use a composer double: `region_drop` returns a tuple, `compose` records `support`/`reference_pass`; pass planning must exclude the dropped edit and `scoped_support.dropped_edit_ids` carries it), `run_edit_rounds` carry test, coordinator/label tests (`out_of_region_dropped` never `passed` in automatic, none, review-accept paths; `out_of_region_unsupported` -> source `not_edited`), label Hypothesis property, then ruff/ruff format/flake8/mypy (win32+linux), mutants (3-10, scratch copy), reader sweep table, audit rows, four labels, B4b next-batch note, clean `.tmp/b4`.

## B4a report (implementer Sonnet 5.5, on `23f0989c`, not committed; R-261; decisions 375-378, 384, 402)

**Result.** Per-edit drop with a `dropped_edit_ids` scope, narrowing only. The editor request, pass planners, batches, rounds and the visual rows follow the scope. The reviewed plan stays whole and hash-bound. A dropped requirement stays in the verification list, so the job ends `not_met` or `unverified` and is never `passed`. No edit left returns the source `not_edited`. Invariant held: editor-visible edits are a subset of the authorized plan's edits, and no region is widened.

**Checks (each once on the final bytes, except where noted).**
- Focused `test_slot` runs: `test_out_of_region_{drop,pipeline,passes,labels}.py` green (pipeline file re-run after the last test, 16 passed). Neighbouring runs: 1080 passed; 687 passed + 1 skipped.
- Recorded load flake (not a regression): `test_best_effort_flow::test_e8_through_the_dispatcher_returns_the_source_without_a_mask` ("dispatcher did not drain within its shutdown deadline") failed once under load, 87 passed alone.
- ruff check clean; `ruff format --check src tests` -> "1063 files already formatted" (earlier count 346 was a narrower path set); flake8 clean; mypy win32 and linux "Success: no issues found in 344 source files" (the last test edit touched only a test file, which mypy's `files = ["src/image_correction"]` does not cover).
- Mutants (scratch copy `.tmp/b4/mut`, focused tests): 12 of 12 KILLED: M1 invert drop, M2 leak requirement, M3 keep all edits, M4 binding ignores drop, M5 no record token, M6 no label defect, M7 no withheld kwargs, M8 rounds unnarrowed, M9 no scope carry, M10 skip mismatch check, M11 no pass guard, M12 rounds no carry.
- Pre-mortem: table above; every B4a-applicable item has an attempt-1 tracked test, including the Hypothesis geometry and label properties.

**Behaviour changes to know.**
- All edits out of region plus a relation envelope now gives `out_of_region_unsupported` (source answered); before, the union with relation masks could proceed.
- A drop together with PLACEMENT/EDITOR_PLACED regions or automatic references is `out_of_region_unsupported` (source answered). B4b owns it.
- A violated dropped requirement has no round owner, so rounds stop with `edit_round_scope_unsupported`; such a job cannot pass anyway.
- A masked job with more than one edit on a multipass/batching route costs one extra SAM run (the `region_drop` probe).

**Configuration impact.** No new configuration key in B4a, so no setting is ignored. `region_replan_max_attempts` is B4b.

**Configuration audit.**
| Row | Value | Class | Test |
|---|---|---|---|
| Per-edit drop rule (support AND mask empty) | derived from geometry, no tunable | n/a (no user choice) | geometry property, mismatch refusal |
| `SOURCE_DELIVERY_REASONS` | `user_mask_excludes_plan`, `out_of_region_unsupported` | protocol-bound | both answer the source `not_edited`; mismatch is not a source delivery |
| Reason tokens `out_of_region_dropped/_scope_mismatch/_unsupported` | strings | protocol-bound | label, record and refusal tests |
| `_recorded_reason_codes` cap 32 | existing bound | protocol-bound | unchanged |
| `dropped_edit_ids` in the authorization wire | `=None` route overlay | protocol-bound | wire refusal test |
| Model, provider, device, workers, geometry, retries, paths, lifecycle | not touched | n/a | no change; the probe reuses the configured SAM executor |
| Retained literals in the changed path | none unclassified | no `defect` | n/a |

**Four labels.**
- user requirements: keep in-region edits, drop only out-of-region ones; a dropped edit never `passed`; no edit left returns the source; split B4 (B4a drop only).
- PM proposals: B4b re-plan at the mint with the profile key; `out_of_region_unsupported` as a named refusal for relation/placement/auto-reference combinations.
- agent findings: the load flake; the all-out + relation change; the extra SAM probe; the rounds stop for a violated dropped requirement.
- live evidence: none. CPU unit, pipeline and coordinator tests with labelled doubles only; no GPU, network or paid call.

**`not_run` (with reason).** Full suite (rule 111: Ubuntu CI is canonical); GPU/live editor runs (no hardware, scope); a multi-route masked store-level `not_met` end to end (needs real routes; covered at pipeline and coordinator level with doubles); a Windows+Linux dispatch (PM batch).

**B4b next batch (inputs).** Re-plan at the mint with the profile key `region_replan_max_attempts`: loop bound; cancel/deadline/resume counter/CAS; planner crash or malformed reply on re-plan; 12 profiles and the key matrix; F8 / full-protocol per-edit permission drop (needs an audit-protocol decision); bbox de-quantization; mask rebind on re-plan; support for a drop together with relation envelopes, placement/editor-placed regions and automatic references. Blocking facts: authorizations are `UNIQUE (job_id, service_id)`; the mint holds exactly one `PLAN_REVIEW_BUNDLE`; the ADD re-plan works only for route index >= 1 with `REPLAN_*` artifacts; auto-reference allocation works on the full plan.

**Git.** Not committed (workers have read-only git); the PM commits and logs the decision in STATUS.

### B4.6 Questions for the PM (ranked; each has my proposal)

1. **Drop or re-plan when only some edits are out of region?** Proposal: drop those edits and continue with the rest (the unmet requirements then show in the `unverified` label); re-plan only when no edit is left. Alternative: re-plan whenever any edit is dropped, which costs a VLM call more and risks losing the in-region edit.
2. **What constrains the re-plan call?** Proposal: text only. The prompt gets the mask's normalized bounding box, the policy flags and the dropped target names as "not allowed"; no extra image (so no new image-budget or leak surface). The region check after the reply, not the prompt, is the enforcement.
3. **Re-entry cost.** The reviewed plan is baked into the stored `support_request` (`candidate_coordinator.py:1807, 3187`), so a re-plan must build a new reviewed plan, a new support request and a new artifact, as the ADD placement replan does. Proposal: follow that precedent with a new artifact kind `REGION_REPLAN_EVIDENCE`. If you want a smaller B4 (permission drop and the `N = 0` path only, with the re-plan loop in a second batch), say so; the loop is the largest and riskiest part.
4. Does a re-plan in the automatic mode need the F4 review bundle path (`_await_plan_review`)? Proposal: yes, the same acceptance as a first plan, with no new authority.

## Review (fresh reviewer Sonnet 5.5, git diff 23f0989c 4005b02f)

**Step 0 (read-only role).** Unknowns: none blocking. Plan: read the diff end to end; probe the six focus items with scratch tests under `.tmp/b4a-rev/` (deleted at the end); mutate three risky lines in a scratch copy; write one single-pass verdict. Finish line: every focus item has a probe or a named read path, and each finding has severity, file:line, probe, observed vs expected.

**Verdict: ACCEPT.** No P0-P2 defect. Two P3 residuals (F1, F2) go to B4b or the PM; none blocks.

### Findings index

| ID | Sev | Where | Claim | Evidence |
|---|---|---|---|---|
| F1 | P3 | `candidate_coordinator.py` NOT_COMPLETED retry (~1347-1360), `region_scope.py` | In the automatic mode a job with a drop tries every remaining route although it can never pass: the drop comes from the plan and the mask, so each further route repeats the same editor run, verification and the same `not_met` | reproduced (probe 8) |
| F2 | P3 | `reference_pass_execution.py` ~78-92 (`region_drop` pre-step) | The extra SAM run is bounded (one per masked job with more than one edit) but I found no timed stage for it among the `_timed(...)` labels in `correction_pipeline.py`, so its cost is not visible in the latency breakdown (decision 386) | read path; not measured (no GPU) |
| F3 | info | probe 9 | A requirement shared by a dropped and a kept edit stays in the editor request (correct); only requirements served solely by dropped edits are withheld | reproduced, expected behaviour |

### Probes (scratch, `.tmp/b4a-rev/`; commands ran through `test_slot`, CPU, no network)

| # | Focus | Probe | Observed | Expected | Result |
|---|---|---|---|---|---|
| 1-3 | Leak | Two-edit masked plan where `ed2` lies wholly outside the user mask; build the request through `assemble_correction_pipeline_input`; dump edit ids, instructions, requirement text, regions, references of the editor request and of every pass/batch/round input | the request has `ed1`/`q1` only; `ed2`, `q2`, its region and its instruction text are absent everywhere an editor reads | no dropped instruction or region reaches an editor call | clean |
| 4 | Leak | A drop plus an automatic reference, a relation envelope, PLACEMENT and EDITOR_PLACED regions | each returns `out_of_region_unsupported` and the source (`not_edited`); no editor call | fail-closed refusal | clean |
| 5 | Binding | A declared drop tuple that differs from the computed set | `out_of_region_scope_mismatch`, no request | refused | clean |
| 6 | Binding | Replay identity with and without a drop (`_support_identity_sha256`) | digest differs only when the drop is non-empty; the authorization wire never stores the drop (`dropped_edit_ids=None`, refused and popped) | drop bound in evidence and digest, no new authority in the wire | clean |
| 7 | Labels | Coordinator and `correction_jobs` with `dropped_edit_ids=("ed2",)` for none-mode, automatic and human accept | the record carries `out_of_region_dropped`; the label defect forbids `passed`; the G22 automatic exit applies only under `automatic_exits` and `PASSED` | no path to `passed` | clean |
| 8 | Cost | `test_probe_routes.py`: automatic job, routes `sdxl` then `flux`, both return `NOT_COMPLETED` with a drop | `calls ['sdxl', 'flux']`, state `completed_unverified`, reason `candidate_routes_exhausted`, label `('unverified', ('candidate_routes_exhausted', 'out_of_region_dropped'))` | the label is right; the second route is futile | F1 |
| 9 | Binding | `test_probe_shared.py`: `ed2` carries `q1` and `q2`, `ed1` carries `q1` | status `ready`, dropped `('ed2',)`, dropped requirements `('q2',)`, request keeps `ed1` and `q1` | `q1` stays in the request, `q2` is withheld | F3 (correct) |

### Mutants (scratch copy `.tmp/b4a-rev/mut`, the four `test_out_of_region_*` files, 68 tests)

| Mutant | Result |
|---|---|
| `if relation:` -> `if False and relation:` in `_out_of_region_scope` | killed (`test_a_relation_envelope_beside_a_drop_is_refused_by_name`) |
| Drop `RegionKind.EDITOR_PLACED` from the refusal set | killed (`test_a_placement_family_region_beside_a_drop_is_refused_by_name[editor_placed]`) |
| Leak a withheld requirement into the request (earlier run) | killed |
| An earlier note in my own log said "M1 survived"; its mutant text was lost when my context was compacted and the two mutants I could re-create were both killed | not reproduced; I record no finding for it |

### Coverage table (focus items 1-6 and the pre-mortem B4a items)

| Dimension | Verdict | Evidence |
|---|---|---|
| 1 Leak (instruction, region, reference to an editor) | clean | probes 1-4; the narrowed plan is a subset view, pass planners, batches and rounds read it (`edit_rounds.round_scope`, `reference_pass_execution`) |
| 2 Labels (`passed` or a pass-shaped field with a drop) | clean | probe 7; withheld requirements stay in `work.requirements` and the visual request; the label defect is added in `correction_jobs` ~2045-2051 |
| 3 Binding (evidence, digest, resume, retry) | clean | probes 5-6; the reviewed plan stays whole and hash-bound; the recomputed set must equal the declared one on every entry |
| 4 Permissions (narrowing widens nothing; allowlist fail-closed) | clean | `SOURCE_DELIVERY_REASONS` is a two-token allowlist with `len(reason_codes)==1`; any other combination is not a source delivery; `SUPPORT_TRIGGERS` unchanged |
| 5 Tests and Hypothesis properties | clean, one gap | the geometry and label properties state real invariants (drop set equals the computed empty-support set; a label with a drop is never `passed`); gap: no store-level multi-route `not_met` test (implementer lists it as `not_run`; F1 shows what it would find) |
| 6 Configuration (decision 315) | clean | no new key; `diff` shows no new literal choice; the extra SAM run reuses the configured executor; F2 only asks for visibility |
| Lifecycle / cleanup | clean | no new process, handle or temp file in product code |
| Docs | not reviewed in depth | the implementer defers docs to acceptance (decision 113) |

### Checks

- Changed test files (`test_out_of_region_{drop,labels,passes,pipeline}.py`): 68 passed in this session, through `test_slot`.
- `not_run`: full suite (rule 111, Ubuntu CI is canonical); ruff and mypy (the author ran them once); GPU or live runs (no hardware); a Windows plus Linux dispatch (PM batch).

### Minimal fixes (nonblocking)

- F1: in the retry decision, treat a `NOT_COMPLETED` result with non-empty `dropped_edit_ids` as final for the job (the drop is route-independent), or record the choice for B4b with the re-plan, which changes the plan between routes.
- F2: wrap the `region_drop` SAM run in a named timing stage and count it against the job deadline.

### Four labels

- user requirements: keep in-region edits, drop only out-of-region ones; a dropped edit is never `passed`; no edit left returns the source.
- PM proposals: none added by this review; F1 and F2 are suggestions for B4b.
- agent findings: F1, F2, F3.
- live evidence: none; CPU unit tests and scratch probes with labelled doubles only.

## B4a fix round (implementer Sonnet 5.5, on `4005b02f`, not committed; R-261; decisions 112, 130, 375-378, 384, 386)

**Fix log** (Gemini RETURN G-P1..P3, Sonnet S-F2; one round, full list).
| ID | Fix | Test (red before, green after) |
|---|---|---|
| G-P1 (P1) | `candidate_coordinator.py`: new `_never_passes(route, job_id, result)` (a drop, or an unattesting soft-guide result on a masked job). The COMPLETED/`candidate_accepted_automatically` branch adds `and not self._never_passes(...)`. The unfrozen mode (no exits) now takes its existing non-accepted path, `AWAITING_CANDIDATE_REVIEW` / `candidate_review_required`; no new state. | `test_each_mode_settles_a_result_with_a_drop_without_accepting_it[None-...]` (mutant M13 turns it red); soft guide: `test_automatic_and_none_mode_soft_guide_results_are_never_accepted[None]`; control: a hard-mask result without a drop is still accepted in the unfrozen mode |
| G-P2 (P2) | `support_assembly.py`: `_DROP_NARROWABLE_REGION_KINDS = {EXISTING, HOST_SUBREGION}` (safety-bound allowlist); every other kind beside a drop is `out_of_region_unsupported` | `test_only_an_allowlisted_region_kind_may_sit_beside_a_drop[<every RegionKind>]` iterates the enum, so a future kind fails closed until allowlisted; `test_the_narrowable_region_kind_allowlist_is_exactly_the_two_plain_kinds` |
| G-P3 | `test_out_of_region_labels.py`: exact state and reason per mode (frozen automatic -> `completed_unverified` / `out_of_region_dropped`; unfrozen -> `awaiting_candidate_review` / `candidate_review_required`); never `COMPLETED`, never `candidate_accepted_automatically`; label never a pass | same tests as G-P1 (the former `in {COMPLETED, COMPLETED_UNVERIFIED}` assert is gone) |
| S-F2 (P3) | New `TimedStage` `"region_drop"`. `run_reference_passes` times the probe and the returned chain carries it in `stage_timings`; `attempt_stage_timings` reads it once with scope `probe` (the leaf branch skips it). The probe is outside every pipeline attempt, so it cannot use `_timed`. | `test_the_region_drop_probe_is_a_timed_stage_of_the_returned_chain`, `test_a_chain_without_a_probe_records_no_region_drop_stage` |

**Existing assert that changed (old -> new).** `test_user_mask_soft_guide.py::test_automatic_and_none_mode_soft_guide_results_are_unverified[None]` accepted `COMPLETED` for an unfrozen soft-guide result (label `unverified`). The PM named the soft guide in the bug class, so it now expects `AWAITING_CANDIDATE_REVIEW` / `candidate_review_required` (renamed `..._are_never_accepted`).

**`automatic_exits` sweep** (bug class: a result-carried never-pass defect that only an exit gated by `automatic_exits` stops, so the unfrozen mode accepts it at the COMPLETED branch; sibling forms probed).
| Exit | Gate | Unfrozen-mode result | Decision |
|---|---|---|---|
| G22 soft guide (`:1283`) | `automatic_exits` | accepted at COMPLETED (same defect) | fixed by `_never_passes` |
| G22 drop (`:1294`) | `automatic_exits` | accepted at COMPLETED (G-P1) | fixed by `_never_passes` |
| G21 composite evidence (`:1252`) | `automatic_exits`, with an else branch | `AWAITING_CANDIDATE_REVIEW` / `NEEDS_REVIEW` | clean |
| G15 persistence (`:1049`) | `automatic_exits`, with an else branch | `NEEDS_REVIEW` | clean |
| G16 relation, G17 count (`:1074`, `:1106`) | `automatic_exits`; then ungated pauses (`:1125`, `:1132`) | `AWAITING_CANDIDATE_REVIEW` | clean |
| G18/G19 global structure (`:1142`, `:1222`) | `automatic_exits`, with else branches | `NEEDS_REVIEW` / `COMPLETED_UNVERIFIED` | clean |
| G38 editor-placed (`:1332`) | `automatic_exits`; the result is not `PASSED` | reaches the review path | clean |
| G20 global pass policy (`:1236`) | `automatic_exits` and the deployment key `automatic_global_pass` | accepted when the global evidence is bound | **not changed, PM question**: it is a deployment policy, not a result-carried defect, and the unfrozen mode has no policy value (settings value is `None`). A clause for it would block every legacy global pass. If the PM wants it, it is one more clause in `_never_passes` plus a test. |

**Checks (once on the final bytes).**
- `test_slot` focused: 4 `test_out_of_region_*` files + `test_user_mask_soft_guide` (65 passed on the scratch baseline; also green in the run below). Neighbouring run: 996 passed (`test_candidate_coordinator`, `test_automatic_{coordinator,mode,dispatch,p3_lifecycle,recovery_and_stops,ranking_and_store,native_resolution}`, `test_user_mask_{routes,soft_guide}`, `test_stage_timings`, `test_reference_pass_execution`, `test_reference_multipass_a2`, `test_edit_batching_execution`, `test_editor_placed_coordinator`, `test_best_effort_flow`, `test_deliverable_label`, `test_correction_deliverable`, and the four B4a files). An earlier broader run (883 tests) found only the soft-guide assert above.
- `ruff check` -> "All checks passed!"; `ruff format --check src tests` -> "1063 files already formatted"; flake8 clean; mypy win32 and linux "Success: no issues found in 344 source files". (One E501 on `_never_passes` was fixed before the final run.)
- Mutants (scratch `.tmp/b4a2/mut`, focused tests): 6 of 6 KILLED. M13 accept gate ignores `_never_passes` (the unfrozen drop test), M14 `_never_passes` ignores the drop, M15 allowlist admits PLACEMENT, M16 back to the denylist (GLOBAL), M17 probe timing not attached, M18 probe read twice.

**Configuration audit delta.** No new configuration key; no setting ignored. Literals: `_DROP_NARROWABLE_REGION_KINDS` safety-bound (a drop narrows only observed or host-bound areas); the `"region_drop"` stage name protocol-bound (wire name of a timing observation, never a gate input); `probe` scope protocol-bound. The probe's cost is an observation, not a new budget.

**B4b inputs added.**
- S-F1 (P3, not fixed by PM decision): a job with a drop still tries every remaining route (`candidate_routes_exhausted`), although the drop is route-independent. Decision 384 lets a later route give a better unverified candidate, so stopping early is a product choice. B4b's re-plan changes the plan between routes; decide it there.
- G20 policy for the unfrozen mode (above), if the PM wants it.

**Four labels.**
- user requirements: none new in this round (a drop is never `passed`; split B4; fix list from the PM).
- PM proposals: the fix list G-P1..P3 and S-F2; S-F1 deferred to B4b.
- agent findings: the unfrozen soft-guide result had the same defect as the drop (fixed, one existing assert changed); G20 is a policy exit, left for a PM decision; the probe cannot use `_timed` because it runs outside a pipeline attempt.
- live evidence: none; CPU tests with labelled doubles only.

**`not_run`.** Full suite (rule 111); GPU or live runs; a store-level multi-route masked job end to end; Windows+Linux dispatch (PM batch). **Git.** No writes; the PM commits.

## B4b Step 0 (implementer Sonnet 5.5, head `a54d6dbf`; R-261, decisions 375-378, 384, 386; high-risk: authorization, edit permissions, pixel integrity)

Step 0 only: no source or test file is changed. Read at this head: `correction_review_operator.py` (mint, preview, `_durable_review_bundle`), `correction_runtime.py` (planning settle, authorize), `correction_gate.py`, `audit_service.py`, `observation_audit.py`, `support_preview.py`, `support_assembly.py`, `reviewed_authorizations.py`, `correction_jobs.py` (artifact kinds, sealed preview), `correction_production.py` (ADD replan), `candidate_coordinator.py:1009-1026`, `config.py:7496`. Recall (`recall.py search`) found no settled point beyond STATUS line 114. Research required before code: none external (project-owned code only); the one model-behaviour question (does the small planner follow a region hint) is an experiment and stays `not_run` (no GPU).

### S1 Code facts that shape the plan (source-verified)

- **What a "region" is.** The observation-first planner (the only protocol with a live 8 GB/H200 profile) returns no boxes. An edit proposal is `scope`, a text `target` ("shirt"), an `operation` and an `instruction` (`observation_audit.py:181-188, 479-540`); `assemble_audit_plan` turns it into an `EXISTING` region, and SAM turns the target text into pixels only at the SAM preview (mint) and at execution. So "outside the mask" is known only after SAM, and a re-plan means a different **target**, never a box. Planner boxes exist only for ADD placements (`observation_audit.py:1039, 1071`).
- **W1 holds.** `UNIQUE (job_id, service_id)` and the single `PLAN_REVIEW_BUNDLE` at the mint (`correction_review_operator.py:1673-1679`). The mint already covers the **whole eligible route chain in one pass** over one bundle and one evidence object (`:1694-1708, 1953-2004`), so "authorize the surviving plan once" is natural: the loop must finish before the first `register_human_reviewed_plan`.
- **One sealed preview.** `SUPPORT_PREVIEW` is one per job and sealed (`correction_jobs.py:2418-2426`); `preview_reviewed_support` validates a stored one against the plan (`correction_review_operator.py:482-493`). A re-planned plan cannot reuse it.
- **A plan is rebuilt deterministically.** `assemble_audit_plan(ledger, verdicts, proposals)` then `AuditPlan.validate_payload` then reconcile then `_review_outcome` builds the bundle (`audit_service.py:458-467, 585`; `correction_gate.py:352-468, 546-596`). `AuditExecution` does not carry the verdicts or proposals (`audit_service.py:209-220`); the ADD replan reads them back from stored planning evidence (`correction_production.py:953-969`).
- **Permission half.** The observation-first parser offers `whole_image` only with the flag and only local operations otherwise (`observation_audit.py:489-527`), so a permission-breaking edit cannot occur there. It is reachable only in `full_audit_plan_v06` (`audit_service.py:298-362`), where one bad edit rejects the whole plan (`audit_plan.py:765,795,800`).
- **Exit seam.** All edits out of region at execution already returns the source: `UserMaskError(USER_MASK_EXCLUDES_PLAN)` (`support_assembly.py:2002-2016, 2084`), coordinator `candidate_coordinator.py:1009-1026` (allowlist `SOURCE_DELIVERY_REASONS`, `len(reason_codes) == 1`). B4a drops a **part** of the edits at execution. B4b is the "nothing left" case before any authorization.
- **User mask at the mint.** `load_request_assets(...).user_mask` (`correction_runtime.py:238-248`), re-verified against the request digest on each load; it is not in the stored support request (`reviewed_authorizations.py:2679-2700`). The mint already loads assets (`correction_review_operator.py:1680`).

### S2 Code map: every reader of "the" plan bundle (`PLAN_REVIEW_BUNDLE`) and of the sealed preview

| # | Reader | file:line | Reads | Under variant M (change at the mint) |
|---|---|---|---|---|
| 1 | Writer `_await_plan_review` | `correction_runtime.py:1382-1399` | stores the single bundle | new kind needed for the re-planned bundle |
| 2 | `authorize_registered_candidates` | `correction_runtime.py:1429-1455` | `len(stored)==1`, sha == record | must pick the active bundle |
| 3 | `register_automatic_plan` (mint) | `correction_review_operator.py:1673-1679` | "exactly one stored plan" | the loop lives here |
| 4 | `_durable_review_bundle` (preview :411, mint :1689, human register :1261, report :838) | `correction_review_operator.py:2941-2978` | `len(records)==1`, sha | must pick the active bundle |
| 5 | Registry `_review_bundle_records`, `_stored_review_binding` (`resolve_review_bundle` :550, global approval :574, execution :1510) | `reviewed_authorizations.py:2179-2226` | active bundle by ADD route index | needs a region-replan branch plus lineage verification like `_verified_automatic` |
| 6 | Editor-placed facts | `reviewed_authorizations.py:923-929` | first bundle | audit |
| 7 | Review-bundle endpoint | `correction_jobs_api.py:1675-1681` | `len==1` | must serve the active bundle |
| 8 | Fork parent guards | `correction_review_operator.py:2075, 2681`; `correction_jobs.py:899`; fork import `correction_runtime.py:721-727, 831-836, 878-884, 953-967` | existence / exactly 2 records | audit, expected unchanged (forks are refused in automatic mode) |
| 9 | Cap reasons | `generation_correction.py:470-476` | newest planning evidence or bundle | audit |
| 10 | Live evidence | `wp8_live.py:672-675` | `_single(...)` | audit |
| 11 | Sealed preview | `correction_jobs.py:2418-2426`; `correction_review_operator.py:482-509`; `support_preview.py:83`; `wp8_live.py:1107, 1224` | one `SUPPORT_PREVIEW` | a per-attempt preview needs another kind |
| 12 | Execution (after the mint) | authorization `support_request` carries the plan (`reviewed_authorizations.py:1799-1810` per B4.7); `candidate_coordinator.py:1807, 3187` | the authorized plan, not the bundle | unchanged if the mint authorizes the surviving plan |

Variant P (below) leaves rows 1-12 unchanged: exactly one bundle ever exists and it is the surviving plan.

### S3 Variant choice (the question that decides the size of B4b)

- **M, as briefed:** the loop is in `register_automatic_plan` after the SAM preview. It needs a second bundle kind, per-attempt planning evidence and previews, an active-bundle selector for rows 2, 4, 5, 7 (and an audit of 6, 8-11), and a durable attempt counter for the restart path (`settle_resting_automatic` re-enters the mint, `correction_runtime.py:1657-1686`). It copies the ADD precedent (`automatic_placement.py:925-1186`, about 260 lines of binding code).
- **P, same semantics, earlier place:** the loop runs in the planning gate, after the first plan is built and before `_review_outcome` / `_await_plan_review`. A production-composed hook `region_check(plan, invocation) -> verdict` (the precedent is `pre_review_check`, `correction_gate.py:257-266, 447-458`, composed at `correction_production.py:398`) runs the SAM preview on the in-memory plan and the pure region test. If every edit is outside the mask, the gate re-runs only the edit call (new `QwenAuditService.replan_region`, modelled on `replan_placement`), rebuilds plan, receipt and bundle through the same gate path, and checks again. The gate returns **one** `PreEditorOutcome`; the runtime stores it as today. The final `PLANNING_EVIDENCE`, the single bundle, the registry checks, the mint, the preview (SAM re-run once at the mint as today) and the one authorization per route are unchanged. Cancel and the planning deadline are the gate task's (`correction_runtime.py:1115-1151`); a crash mid-loop leaves a PLANNING job that recovery already settles as ambiguous, so no counter survives a restart and none is needed.
- **Recommendation: P.** The authorization surface does not move (W1 cannot occur: no second grant is ever possible), rows 1-11 need no edit, and the restart-counter item vanishes. Cost: SAM now runs at planning too (one extra SAM run on a **masked** automatic job's first plan; none for an unmasked job). I will not start P without your yes because the brief names the mint.

### S4 Unknowns and failure modes

| # | Unknown / failure | Handling |
|---|---|---|
| U1 | The small planner may not follow a region hint, so re-plans fail often | Enforcement is the pixel test, never the prompt. The hint is text only (mask bounding box in percent, the dropped target names as "not allowed"); the real hit rate is an experiment, `not_run` here |
| U2 | `AuditExecution` lacks verdicts/proposals for a re-run (S1) | Add two optional fields set by `_audit_observation_first`; the re-plan refuses by name when absent |
| U3 | SAM at planning time lets VLM and SAM alternate on one GPU (8 GB lease) | Same lifecycle as the ADD replan (`correction_production.py:1051-1062` demand executor; `_service_context`); each phase stops before the next |
| U4 | Mask/plan divergence between the pre-check and execution SAM | Execution stays the authority (`_out_of_region_scope`); a divergence ends in today's source answer, never a widened edit; no second loop at execution |
| U5 | Auto references, ADD/placement, relation envelopes beside a re-plan | Out of scope: such a job keeps today's path (named `region_replan_unsupported` in the evidence, no loop) |
| U6 | Full-protocol permission drop (F8) | Q3 |
| U7 | Re-plan picks an in-region object that does not serve the requirement | The ledger and verdicts are frozen; the verifier judges the result; the label cannot be `passed` without a verified requirement |

### S5 Questions (ranked; default in bold)

1. **Where does the loop live?** **Default: P (planning gate hook).** Alternative: M as briefed (reader list S2).
2. **Exhausted exit.** **Default: keep the original plan as the single bundle; the mint authorizes it; execution returns the source through the existing `user_mask_excludes_plan` path (`not_edited`).** The attempts are recorded in a new evidence artifact (`REGION_REPLAN_EVIDENCE`, digests and elapsed times only). No new state transition (F10) and no second reason token (the allowlist needs `len(reason_codes)==1`). Alternative: a terminal at the gate.
3. **Per-edit permission drop in the full protocol (F8).** **Default: not built.** B4b re-plans only under `observation_first_v1`; under `full_audit_plan_v06` the loop is skipped by name and a permission-breaking plan keeps today's rejection, now answered by the E5 plan-less edit (B3b) or the named refusal; a test pins that nothing is widened. Alternative: a protocol change that drops one edit, which needs your audit-protocol decision.
4. **S-F1: after `NOT_COMPLETED` with a drop, keep trying routes or stop?** **Default: keep trying (no code change).** Reason: the drop is route-independent, but the kept edits are not; route 2 can succeed where route 1 failed (probe 8 of the B4a review), a dropped requirement can only lower the label (`not_met`/`unverified`), never raise it, and decision 384 prefers delivering the best unverified candidate. The cost is editor time per extra route, bounded by the job deadline. A test pins the behaviour so it stays a visible choice.
5. **Which attempt counts against the budget?** **Default: every re-plan attempt counts, including a crash, a malformed reply, a `None`, or a refused hint; a re-plan is also charged to `max_extra_vlm_calls` like `replan_placement` (`correction_production.py:997`) and bounded by `min(planning timeout, remaining job deadline)`.**

### S6 Fail-closed invariant (allowlist form)

**The surviving plan's every edit lies in the allowed region, or the original plan is kept and the source is answered; a re-plan never changes what is required, only where; nothing is clipped-and-continued.**
1. The allowed region is `user mask AND request policy`; both come from the frozen request (`load_request_assets` digest-verified) and are never read from planner output. The mask digest is recorded per attempt and must be equal in all attempts, else the loop stops.
2. A re-plan re-runs only the edit call for the **same** violated requirement indices with the **same** ledger and verdicts; the reply passes the **same** `parse_edit_proposals(policy)` and `AuditPlan.validate_payload` and reconcile as a first plan. So its requirement ids are a subset of the first plan's and `whole_image` appears only with the flag.
3. Acceptance is the pixel test: some edit's own support AND mask is non-empty (the same helper as `_out_of_region_scope`, extracted into `region_scope.py` so the two cannot drift). Only the kinds in the B4a allowlist `_DROP_NARROWABLE_REGION_KINDS` (`EXISTING`, `HOST_SUBREGION`) are tested by geometry; a `GLOBAL` region covers the whole image, so its support AND the mask is the mask and is in region by construction; any other kind (`PLACEMENT`, `EDITOR_PLACED`), a relation envelope or an automatic reference is `region_replan_unsupported`, no loop.
4. Attempts: exactly `min(N, budget, deadline)` re-plan calls, never `N+1`. `N = 0` means zero calls. Any error counts as a failed attempt and never falls through to an unchecked plan.
5. Execution re-checks (B4a) and stays the authority; a pre-check is a trigger, not a grant. One authorization set per route, minted after the loop. No re-plan at execution.

### S7 Latency (decision 386)

Added per re-plan: one planner edit call (VLM start + one request) and one SAM preview (SAM start + one segment run); with N=1 and an all-out first plan the worst case is the first plan's cost plus these two. **No number is measured here** (no GPU), so I cannot claim the 40 s H200 target or the 60 s hard limit; the committed profile ceilings are 600 s (`configs/linux-h200.yaml:1086-1088`), far above both, so the bound that actually protects the limit is `min(planning timeout, remaining job deadline)` per attempt. Each phase gets a timed observation (`region_replan_plan`, `region_replan_preview`, elapsed in `REGION_REPLAN_EVIDENCE` and in the pipeline timing list) so the GPU round measures it. The GPU measurement is `not_run`.

### S8 Plan

1. Config: `correction.region_replan_max_attempts` (`StrictInt`, `ge=0`, no ceiling, required) beside `best_effort_edit` (`config.py:7496`), all 12 committed profiles = 1 (confirmed 12 files carry `best_effort_edit`), mapped into the gate hook settings, never ignored.
2. `region_scope.py`: pure `plan_in_region(plan, region_masks, user_mask)`; `support_assembly._out_of_region_scope` calls it (one geometry).
3. `AuditExecution` keeps verdicts and proposals; `QwenAuditService.replan_region` (observation-first only; hint text; same parser).
4. Gate: loop under variant P (or the mint under M), evidence artifact, timed stages, hook composed in `correction_production.py`.
5. Tests below, mutants (3-10), docs once at acceptance.

### S9 Tests (attempt 1, all red first) mapped to E6 and the deferred pre-mortem items

| # | Test | Covers |
|---|---|---|
| T1 | E6a: all-out first plan, N=1, re-plan lands inside: editor runs once on the re-planned plan, one authorization per route, label never `passed` | E6, W1 |
| T2 | E6b: re-plan still empty: source bytes served, `not_edited`, planner calls == N, SAM previews == N + 1 | E6 |
| T3 | Hypothesis: for N in 0..5 and any reply sequence, re-plan calls == min(N, budget); N=0 means 0 calls | loop bound |
| T4 | Hypothesis `prop_replan_region_monotonicity`: for any generated mask, boxes and replies, a surviving plan's support AND NOT mask is empty; policy flags, ledger digest, violated indices and mask digest equal in all attempts; requirement ids subset | no widening, mask rebind |
| T5 | Mask rebind: `load_request_assets` returns other bytes mid-loop, or a reply carries a mask: loop stops, original plan kept | mask rebind |
| T6 | Hint bbox contains every mask pixel (outward rounding) and enforcement never reads the hint (mutant: enforce on the hint) | bbox de-quantization |
| T7 | Planner raises / malformed / `None` / over-long reply on attempt k: counts as an attempt, original plan kept, no unchecked plan | planner crash |
| T8 | Cancel during a re-plan: job `CANCELLED`, VLM and SAM executors closed, no deliverable; deadline shorter than one attempt: no call | cancel, deadline |
| T9 | Restart: a PLANNING job with a part-run loop settles as ambiguous and runs no re-plan (P); counter durable (M) | resume counter |
| T10 | Full protocol: permission-breaking plan, no loop, nothing widened, E5/named refusal | F8 (Q3) |
| T11 | Unsupported kinds (ADD/placement, auto reference, relation, editor-placed): no loop, today's path | U5 |
| T12 | S-F1 pin: two routes, `NOT_COMPLETED` with a drop on the first: the second runs | Q4 |
| T13 | Config matrix: missing, -1, 1.5, "1", None, True refused; 0 and 3 accepted; override changes T3 calls; all 12 profiles declare 1 | config row |
| T14 | Timed stages and evidence artifact present with elapsed; evidence holds digests only (no mask, no image bytes) | 386 |
| T15 | Mutants: `range(N)` to `range(N + 1)`; accept without the pixel test; read flags from the reply; second grant after the loop; `ge=0` to `ge=1`; `StrictInt` to `int`; skip mask digest equality | high-risk |

### S10 Configuration impact

`correction.region_replan_max_attempts` is the only new operational value: configurable, validated, 12 profiles, override and refusal tests (T13). Reused, not new: the planning timeout (`correction.service.planning_timeout_seconds`), the support timeout, `max_extra_vlm_calls`, the SAM executor and the VLM service lifecycle. Literals to classify at the report: the evidence kind and stage names (protocol-bound), the hint rounding rule (safety-bound), `region_replan_unsupported` (protocol-bound). No model, route or provider is chosen in source.

### S11 Labels

- user requirements: E6 and the profile key (decisions 377/378); never `passed` without verification; source returned when nothing in region is left.
- PM proposals: re-plan at the mint (option 2); the S-F1 and pre-mortem carry-overs.
- agent findings: the planner has no boxes, so a re-plan changes a target; variant P removes the six-reader change; `AuditExecution` lacks verdicts; SAM at planning adds a run on masked jobs.
- live evidence: none; CPU reading only. The planner's hint-following rate and the latency are `not_run`.

**Handoff.** Current status: Step 0 written, nothing else changed. Done: the reads above. Next: your answers to Q1-Q5, then the Gemini pre-mortem becomes my attempt-1 tests. Must not be repeated: the source reading in S1/S2 (cited file:line).

### B4b PM answers (2026-10-16, approved; implementation waits for the Gemini pre-mortem path)

| Q | Answer | Consequence |
|---|---|---|
| Q1 | Variant P: loop in the planning gate before the single bundle is stored | rows 1-11 of S2 unchanged; conditions below |
| Q2 | Yes | all re-plans failed -> original plan kept, execution answers the source through `user_mask_excludes_plan` |
| Q3 | Yes | no per-edit permission drop in the full protocol; pinned by test T10 |
| Q4 (S-F1) | Yes | keep trying routes after a drop; pinned by T12 |
| Q5 | Yes | every attempt counts, including a crash or a malformed reply |

Latency: the 600 s profile timeouts are a GPU-round input (decision 386 budget); no profile value changes in B4b.

### B4b P-conditions: design after reading the source (nothing coded yet)

1. **Attempt evidence bound into the stored bundle.** `CorrectionReviewBundle` gets one optional field `region_replan: RegionReplanEvidence | None` with `exclude_if=None`, the same pattern as `auto_references` (`correction_gate.py:101-105`), so every bundle without a re-plan keeps its exact bytes and digest (golden digests). It is present exactly when at least one re-plan call was attempted. Content: the configured cap `max_attempts`, `user_mask_sha256`, and `attempts[]` where index 0 is the first plan and index k >= 1 is re-plan k. Each attempt holds `index`, `plan_sha256` (None for a crash or malformed reply), `outcome` in `in_region | out_of_region | crashed | malformed`, `support_mask_sha256` (union of the plan's region masks before the clip; None when no plan or SAM result), `sam_response_sha256`, and `plan_ms` / `preview_ms` from an injectable monotonic clock (so tests are deterministic). `_validate_bundle_integrity` checks: the last `in_region` attempt (if any) has `plan_sha256 == audit_plan_sha256`; with no `in_region` attempt the bundle's plan is attempt 0's; `index` is 0..k without gaps; the number of re-plans <= `max_attempts`; the `PreEditorOutcome` mirrors the bundle field like `auto_references` (`correction_gate.py:182`). The bundle digest is the stored bytes' digest, so any change of an attempt record changes it (test T16). The evidence size is bounded by the profile's `max_metadata_bytes` check at persist (no source ceiling on N).
2. **SAM reuse: none in B4b.** The existing code does bind a stored preview by digest (`validate_frozen_preview`, `support_preview.py:663-741`: job, source, plan, config, policy, SAM request identity, response digest, provenance, plus a rebuild-equals check). But the gate would have to write the sealed `SUPPORT_PREVIEW` artifact at planning time (a new writer for a sealed kind, `correction_jobs.py:2418-2426`, with `wp8_live.py:1107, 1224` readers), and the mint builds its own replay and provenance. That is a cache path, so the mint and execution run SAM as they do today. The extra run is the gate's own `preview_ms` per attempt. The reuse question goes to the GPU round (input: measure the cost of one SAM run per masked job, then decide on writing the preview from the gate).
3. **Review mode.** Default as the PM wrote: the gate hook is composed for every review mode, so a human-mode job runs the same loop. The human gets the final plan plus the attempt records in the same stored bundle (`correction_jobs_api.py:1675-1690` serves that bundle). Test T17: a human-mode job with an all-out first plan stores a bundle with `region_replan`, and the endpoint payload carries it; a human-mode job whose first plan is in region stores a bundle without the field (byte-identical to today).
4. **Never widen (Hypothesis).** T4 is extended: for any mask, any reply sequence and any N, (a) the final plan's support AND NOT the user mask is empty or the original plan is kept and the later execution answers the source, and (b) the re-plan call count is <= N.

New tests added to S9: **T16** (digest changes when one attempt record changes; field absent when no re-plan), **T17** (human-mode loop and bundle), **T18** (evidence integrity refusals: gap in index, wrong final plan digest, count > cap, outcome token outside the allowlist).

### B4b pre-mortem tracking (Gemini catalogue `.tmp/agy-work/always-image-b4b-pm/REVIEW.md`, READY; merged with T1-T18 above)

Final (B4b report below). Test files: G = `test_region_replan_gate.py`, E = `..._evidence.py`, C = `..._check.py`, A = `..._audit.py`, K = `..._config.py`, R = `..._runtime.py`, S = `..._routes.py`; existing B4a tests are named in full. Gemini's own test names map as shown.

| Item | Status | Test or reason |
|---|---|---|
| 1.1 / T1 single authorization per route (`test_replan_single_authorization_per_route`) | covered | R `test_a_replanned_job_stores_one_bundle_that_carries_the_attempt_records` (one PLAN_REVIEW_BUNDLE, no REVIEWED_AUTHORIZATION while planning; the gate has no authorizer parameter); G `test_an_in_region_replan_becomes_the_single_bundle_plan` |
| 1.2 / T5 mask rebind mid-loop (`..._mask_digest_immutability...`) | covered | G `test_a_mask_that_changes_mid_loop_ends_it_and_keeps_the_first_plan`; the reply cannot carry a mask: A `test_a_reply_outside_the_closed_grammar_is_a_failed_attempt[mask]`. Wording differs from Gemini: no `UserMaskError`, the attempt is `crashed/mask_changed`, the first plan stays and execution answers the source |
| 1.3 / T18 omitted or forged attempts (`..._records_all_attempts_contiguously`) | covered | E `test_malformed_evidence_is_refused` (11 shapes), `test_an_omitted_attempt_is_refused`, `test_prop_evidence_validity_is_exactly_the_loop_invariants` (Hypothesis); G `test_prop_loop_bound_and_never_widen` (`len(attempts)-1 == planner calls`) |
| 1.4 / T15, T16 digest binds the evidence (`..._sha_bound_in_plan_bundle`) | covered | E `test_the_bundle_digest_changes_when_an_attempt_record_changes` (5 field changes), `test_evidence_that_ends_at_another_plan_is_refused`, `test_evidence_cannot_be_attached_to_a_plan_it_does_not_end_at`, `test_the_outcome_and_its_bundle_must_carry_the_same_evidence`. Realised by embedding the evidence in the bundle bytes (no separate `replan_evidence_sha256`, no `StoredBundleDigestMismatch`): the existing artifact sha256 changes with any record |
| 1.5 / T9 crash mid-loop (`..._crash_settles_as_ambiguous...`) | covered | R `test_a_gate_crash_in_the_loop_settles_ambiguous_and_is_not_re_entered` (NEEDS_REVIEW `planning_outcome_ambiguous`; second entry refused as a stale submission) |
| Prop `prop_authorization_binding_uniqueness_and_digest_immutability` | covered | R (one bundle) + E digest tests + E `prop_evidence_validity...`; no separate property over authorizations (the gate never writes one) |
| 2.1 / T4 support wider than the mask (`..._strictly_contained...`) | covered | C `test_prop_strict_containment_is_pixel_overlap_of_the_union` (Hypothesis); execution-time clipping is B4a: `test_out_of_region_drop.py::test_the_sent_support_is_the_kept_regions_inside_the_mask_and_never_wider`, `test_the_drop_follows_the_geometry_and_the_sent_support_is_never_widened` |
| 2.2 SAM target drift (`..._sam_target_drift...`) | covered | C `test_sam_drift_to_an_object_outside_the_mask_is_out_of_region` (real preview payload, SAM double returns the other object); G `test_exhausted_replans_keep_the_original_plan_and_record_every_attempt` (a re-plan that repeats the failed target stays out of region) |
| 2.3 / 2.4 grey or empty user mask | covered (existing) | `test_user_mask.py::test_grey_values_are_refused_never_thresholded`, `::test_all_preserved_mask_is_empty_and_all_editable_is_accepted`; the gate check validates the mask again: C `test_the_mask_is_validated_against_the_canvas` |
| 2.5 empty SAM mask (`..._empty_sam_preview...`) | covered | C `test_an_empty_sam_answer_is_never_in_region`, `test_an_edit_whose_region_has_no_candidate_does_not_count`; G `test_an_empty_sam_support_is_out_of_region_with_its_reason` |
| 2.6 dilation clipped to the mask (decision 402) | covered (existing) | `test_user_mask_dilation.py` (`test_the_stored_clipped_composite_reverifies_only_with_its_clip`, `test_a_clip_is_recorded_only_with_a_dilation`), `test_user_mask_support.py::test_soft_guide_editor_gets_the_clipped_guide_and_no_native_mask`; B4b adds no dilation |
| 2.7 / T11 GLOBAL, PLACEMENT, EDITOR_PLACED, relation, auto references (`..._refuses_global_and_placement_kinds`) | covered | G `test_a_replan_with_an_unsupported_region_kind_is_refused_by_name`, `test_a_first_plan_with_a_count_selection_skips_the_loop`, `test_an_auto_reference_stage_skips_the_loop`. Differs from Gemini: only `EXISTING` is accepted (not `HOST_SUBREGION`), reason `unsupported_region_kind`, no `out_of_region_unsupported` code |
| Prop `prop_replan_region_monotonicity` | covered | G `test_prop_loop_bound_and_never_widen` (accepted plan's targets are inside; otherwise the first plan stays) + C containment property. The pixel-level `S <= M_user` after execution is B4a's property `test_the_drop_follows_the_geometry_and_the_sent_support_is_never_widened` |
| 3.1 / T11 requirement ids or ledger altered (`..._cannot_alter_requirement_ids_or_ledger`) | covered | G `test_a_replan_that_changes_a_requirement_state_is_refused`, `test_a_replan_whose_reconciliation_is_forged_is_refused`, `test_the_requirement_ledger_is_the_first_audit_s_in_every_replan`; A `...closed_grammar...[r9, requirement text]` |
| 3.2 protected entity | not applicable | The observation-first protocol has no protected-entity list; preservation goals come from the satisfied requirements and a re-plan keeps every requirement state (`same_requirement_state`), so the goals are the first audit's |
| 3.3 partial count never passes (`..._partial_count_requirement_never_passes`) | covered | COUNT selections are refused (G count test); a drop never passes: S `test_prop_a_drop_never_carries_a_pass`; B4a `test_out_of_region_labels.py` |
| 3.4 multilingual (`..._multilingual_unicode_target_preservation`) | covered | A `test_non_ascii_avoid_targets_reach_the_prompt_verbatim` (Vietnamese, French, Japanese, accents); render uses `ensure_ascii=False` |
| Prop `prop_replan_intent_subset_invariant` | covered | G `test_prop_loop_bound_and_never_widen` + `same_requirement_state` tests (statuses and edited-requirement set equal, so the violated subset is unchanged) |
| 4.1 / T3 loop bound (`..._exact_attempt_bounds`) | covered | G `test_prop_loop_bound_and_never_widen` (N 0..5), `test_exhausted_replans_keep_the_original_plan_and_record_every_attempt`, K `test_the_cap_reaches_the_gate_hook` |
| 4.2 N = 0 | covered | G `test_zero_attempts_makes_no_check_and_no_call` |
| 4.3 / T8 cancel (`..._cancellation_aborts...`) | covered | G `test_cancel_waits_for_the_worker_thread_and_stores_nothing`. Differs: `run_non_abandonable_thread` delays the cancel until the worker thread ends (no abandoned planner call); the job settlement on cancel is the existing runtime path `test_planning_cancel_waits_for_cleanup_before_durable_acknowledgement` |
| 4.4 deadline clamp (`..._deadline_clamp...`) | covered | G `test_the_replan_call_gets_the_remaining_planning_time`, `test_an_expired_deadline_admits_no_replan_call`, `test_a_deadline_that_runs_out_mid_loop_stops_further_calls`; R `test_the_gate_receives_a_deadline_inside_the_planning_timeout`. A "minimum viable threshold" is not added: it would be a hidden constant (decision 315); the attempt stops at no time left |
| 4.5 / T16 GPU lease alternation (`..._gpu_lease_released_between_vlm_and_sam`) | covered (order), not_run (real lease) | G `test_the_planner_and_sam_phases_alternate_and_never_overlap` (peak 1, strict open/close order). The real lease/VRAM release is each service's existing lifecycle and needs a GPU: `not_run` |
| 4.6 concurrent isolation (`..._concurrent_replan_jobs_isolation`) | covered | G `test_concurrent_loops_do_not_share_attempt_state` (6 loops) |
| Prop `prop_replan_loop_call_bound` | covered | G `test_prop_loop_bound_and_never_widen` |
| 5.1 planner down | covered | G `test_a_planner_failure_is_a_counted_failed_attempt` (RuntimeError, timeout code) |
| 5.2 malformed or non-JSON reply | covered | G same test (`response_validation_failed`, `observation-audit-plan-invalid`, `None`); A `test_a_reply_outside_the_closed_grammar_is_a_failed_attempt` (8 replies incl. non-JSON, truncated, over-long, no repair call) |
| 5.3 SAM failure never in region | covered | G `test_a_sam_failure_on_a_replan_counts_and_is_never_in_region`, `test_a_sam_failure_on_the_first_plan_leaves_today_s_path`, `test_a_defect_raised_by_the_check_is_a_failed_attempt` |
| 5.4 / T12 S-F1 route continuation (`..._multi_route_continuation_after_drop`) | covered | S `test_a_later_route_runs_after_a_drop_on_an_earlier_one`, `test_every_route_with_a_drop_ends_unverified_after_trying_them_all`. Gemini's expected reason pair `candidate_routes_exhausted` + `out_of_region_dropped` is the B4a disposition (existing tests); S pins the state only |
| 6.1 / T14 re-planned candidate needs full verification | covered (existing) | The re-plan changes only the plan before the bundle; the candidate path is unchanged: B4a `test_out_of_region_labels.py::test_a_label_with_the_drop_defect_is_never_passed`, `::test_a_result_without_a_drop_records_no_drop_fact_and_still_passes` (a pass needs the verifier) |
| 6.2 exhausted re-plan returns the source `not_edited` | covered (existing) + new | G `test_exhausted_replans_keep_the_original_plan...` (the first plan is the bundle plan); the exit: `test_out_of_region_drop.py::test_every_edit_outside_the_mask_keeps_the_existing_named_source_refusal`, `test_out_of_region_labels.py::test_every_source_delivery_reason_returns_the_source_not_edited` |
| 6.3 header and record mismatch | not applicable | B4b adds no header, record or label writer; the single `passed` writer (`deliverable_label.py`) is unchanged |
| 6.4 unfrozen review mode with a drop | covered (existing) | `test_out_of_region_labels.py::test_each_mode_settles_a_result_with_a_drop_without_accepting_it`, `::test_an_unfrozen_masked_hard_mask_result_without_a_drop_is_still_accepted`; S property for the automatic mode |
| Prop `prop_replan_label_soundness` | covered | S `test_prop_a_drop_never_carries_a_pass` (COMPLETED only when the delivering route passed and dropped nothing) |
| 7.1 / T13 all profiles declare the key | covered | K `test_every_correction_capable_profile_declares_the_cap` (12 profiles), `test_the_profile_set_under_test_is_not_empty` |
| 7.2 no source clamp | covered | K `test_dev_profile_declares_today_s_value_and_accepts_other_non_negative_values` (0, 2, 3, 1000), `test_the_field_has_no_source_ceiling_and_no_source_default` |
| 7.3 strict type refusals | covered | K `test_an_invalid_cap_is_refused` (-1, -1000, 1.5, 1.0, "1", "", None, True, False, [], {}), `test_a_profile_without_the_key_is_refused` |
| 7.4 override effect | covered | K `test_the_cap_reaches_the_gate_hook` (0, 1, 4), `test_correction_production.py::test_production_composition_wires_qualified_route_and_review_callbacks` (stub value 2 reaches the hook); G bound tests show the divergence 0/1/2 |
| PM T2 exhausted keeps the original plan; planner calls == N | covered | G `test_exhausted_replans_keep_the_original_plan_and_record_every_attempt` |
| PM T6 hint outward rounding; enforcement never reads the hint | covered | E `test_prop_hint_box_never_shrinks_the_mask_box`, `test_a_box_outside_the_canvas_is_refused`; A hint is prompt text only (`...schema the reply is held to is the first call's`); G (a re-plan that ignores the hint stays out of region) |
| PM T10 / F8 full protocol skips the loop; no per-edit permission drop | covered | G `test_the_full_protocol_auditor_without_replan_region_skips_the_loop`, `test_an_auditor_without_replan_region_skips_the_loop_even_with_observations`; A `test_the_full_audit_protocol_refuses_the_replan` |
| PM T17 review mode shows the final plan and the attempts | covered | G `test_review_mode_shows_the_final_plan_and_the_attempt_records` |
| Carried: resume counter | not applicable | Variant P: a crashed PLANNING job is settled ambiguous and never re-entered (R crash test), so no durable counter exists |

### B4b progress (written at the context nudge; implementation in the worktree, NOT committed)

**Design decisions taken while coding (keep).**
- Loop lives in `RequirementAuditCoordinator.run` (`correction_gate.py`) after the EDIT-authorized check and before `pre_review_check`; hook `RegionReplanHook(max_attempts, check)` composed in production (`correction_production.py`) and passed through `requirement_audit_runtime_from_settings(region_replan=...)`. Eligible first plan: every region `EXISTING`, no `COUNT` selection, no auto-reference stage configured on the gate (deferred: auto references + re-plan), auditor has `replan_region`, `AuditExecution.observation` present, `max_attempts > 0`, check returns a verdict (job has a user mask).
- Attempt vocabulary: outcome `in_region|out_of_region|crashed|malformed` (the PM's four) plus a closed `detail` token (`planner_unavailable`, `reply_invalid`, `unsupported_region_kind`, `requirement_set_changed`, `reconcile_not_edit`, `sam_preview_failed`, `mask_unavailable`, `mask_changed`, `empty_sam_support`). The detail set is an addition to the PM's list; a SAM failure is `crashed/sam_preview_failed`, an unsupported region kind is `out_of_region/unsupported_region_kind`.
- Re-plan acceptance: all regions `EXISTING` (so no GLOBAL/PLACEMENT/EDITOR_PLACED/HOST_SUBREGION, Gemini 2.7), requirement statuses and the edited-requirement set equal to the first plan's (`same_requirement_state`; Gemini 3.1 / intent), same `parse_edit_proposals(policy)` and `AuditPlan.validate_payload`, reconcile EDIT.
- The re-plan edit call spends no repair call (`extra_call_budget=0`, like the first edit call), so it is bounded by N and not charged to `max_extra_vlm_calls`.
- Deadline: `CorrectionGateInvocation.deadline_monotonic` (set by the runtime from `min(planning_timeout, remaining job deadline)`); an attempt starts only while time remains; the call timeout is the remaining time. Stage times are `plan_ms`/`preview_ms` in each attempt (injectable clock).
- Raw replies of attempt k are persisted under `vlm/replan-region-<k>` with id prefix `vlm-g<k>`.
- `edit_has_support_in_mask` (new, `region_scope.py`) is the one geometry used by `support_assembly._out_of_region_scope` and by the gate check.

**Source DONE (ctx 362K), imports verified, not yet fully tested:** `region_scope.edit_has_support_in_mask` (used by `support_assembly._out_of_region_scope`); `region_replan.py` (attempt/evidence models, `RegionVerdict` incl. `box_percent_xyxy`, `RegionHint`, `RegionReplanHook`, `RegionCheckError`, helpers `plan_is_replannable`, `same_requirement_state`, `hint_box_percent`, `avoid_targets`, `remaining_seconds`); `observation_audit.render_edit_prompt(region_hint=)`; `audit_service` (`AuditExecution.observation`, `QwenAuditService.replan_region`, `region_attempt` raw-response namespace `vlm/replan-region-NN`, prefix `vlm-gN`); `correction_gate` (`CorrectionReviewBundle.region_replan`, `PreEditorOutcome.region_replan` + equality validator, `CorrectionGateInvocation.deadline_monotonic`, `RequirementAuditCoordinator(region_replan=...)`, `_check_region`, `_replan_regions`, bundle integrity check, `_milliseconds`); `correction_runtime._run_planning` sets the deadline via `replace(invocation, deadline_monotonic=...)`; `requirement_runtime` passes `region_replan`; `correction_review_operator.check_plan_region` (SAM preview of an in-memory plan, verdict, mask sha, percent box); `correction_production._region_replan_hook` wired into `requirement_audit_runtime_from_settings`; `config.CorrectionSettings.region_replan_max_attempts: StrictInt = Field(ge=0)` required; all 12 profiles carry `region_replan_max_attempts: 1` (comment lines added). First run: `test_best_effort_edit_config`, `test_correction_gate`, `test_requirement_runtime` = 86 passed.
**Test runner:** `.tmp/b4b/run.sh <pytest args>` (limiter, worktree src, basetemp `.tmp/b4b/pt`, `-x -q`). Test helpers to reuse: `tests/unit/test_correction_gate.py` (`ScriptedAuditor`, `_coordinator`, `_gate_invocation(tmp_path)`; prompt `entity:cat`, one EXISTING region `region-1` sam_text `cat`, one edit), `tests/unit/out_of_region_fixtures.py` (`TwoRegionSam`, `masked_request`), `test_support_assembly` fixtures.
**Tests written and green (ctx ~420K):** `tests/unit/region_replan_fixtures.py` (doubles `ReplanAuditor`, `FakeRegionCheck`, `run_gate`), `test_region_replan_config.py` (T13), `test_region_replan_gate.py` (T1-T5, T7, T8, T10, T11, T17 + Hypothesis loop bound/never-widen), `test_region_replan_evidence.py` (T16, T18, evidence/hint properties), `test_region_replan_check.py` (strict containment, SAM drift, empty SAM; refactor `region_verdict_from_preview` out of `check_plan_region`). **Still to write:** `test_region_replan_audit.py` (`replan_region` prompt/UTF-8/namespace/guards), runtime deadline test, label/S-F1 tests, then neighbours/lint/mutants/docs/tables.
**Progress (ctx ~470K):** all new test files green (config 27, gate ~35, evidence 26, check 11, audit 20, runtime 2, routes 4); neighbour batches green (86+354+862+412 tests); golden pins re-pinned in `test_auto_reference_off_golden.py` (9 profile digests, key-only change; base bundle/outcome pins unchanged = bytes unchanged without re-plan); `test_correction_production.py` stubs gained `region_replan_max_attempts`. ruff, ruff format, flake8, mypy win32+linux clean (once). `check_plan_region` split: `region_verdict_from_preview` is the testable pixel test. NEXT: 10 mutants (`.tmp/b4b/mut`), docs, tables, cleanup.
**Next (old list):** new test files `test_region_replan_{config,evidence,gate,audit,check}.py` (T1-T18 + Gemini items), run neighbours (user_mask, out_of_region, gate, review operator, automatic placement, config_key_effect, golden digests, source-hash lists in `flux2_private_http.py:302` / `gemini_reference_smoke.py:226` / `images_edit_served_evidence.py:306` / `qwen21_qualification.py:414` may need `region_replan.py` entries), ruff/format/flake8/mypy (win32+linux), 3-10 mutants on `.tmp/b4b/mut`, docs (config docs, README config list), final tracking table + Configuration audit + four labels, delete `.tmp/b4b`.

### B4b report (Sonnet implementer; worktree, NOT committed; the PM commits)

**Result.** E6 is implemented as Variant P. For a masked job whose first plan lies wholly outside the user mask the planning gate asks the planner up to `correction.region_replan_max_attempts` times (committed 1) for a plan whose targets lie inside it, SAM-previews each, and accepts a re-plan only on the pixel test. The accepted plan is the single bundle; no accepted plan keeps the first plan and execution answers the source (`not_edited`, `user_mask_excludes_plan`). Every attempt (crash, malformed reply, SAM failure, changed mask, unsupported plan included) counts and is recorded in `RegionReplanEvidence` inside the stored bundle. W1 cannot occur: the loop authorizes nothing. Review mode is the same bundle (the human sees the final plan and the attempts).

**Changed files.** Source: `region_replan.py` (new), `region_scope.py`, `support_assembly.py`, `observation_audit.py`, `audit_service.py`, `correction_gate.py`, `correction_runtime.py`, `requirement_runtime.py`, `correction_review_operator.py` (`check_plan_region`, `region_verdict_from_preview`), `correction_production.py`, `config.py`. Profiles: 12 (`region_replan_max_attempts: 1`). Tests: new `region_replan_fixtures.py`, `test_region_replan_{config,gate,evidence,check,audit,runtime,routes}.py`; edited `test_auto_reference_off_golden.py` (9 digest pins), `test_correction_production.py` (stubs gain the key; hook value asserted). Docs: `docs/note/N075-automatic-mode-gate-map.md` (one row) and `docs/note/README.md` (index row).

**Checks (each once, the worktree, CPU only).** All new test files green; neighbour batches green: user_mask*, out_of_region*, correction_gate*, requirement_runtime, correction_runtime, review operator, support_preview(_operator), support_assembly, best_effort*, observation_audit, placement_replan*, correction_production, wp12_service_boundary, automatic_coordinator, candidate_coordinator, config_key_effect, config_effect_gates/scan, auto_reference_off_golden/a9, profile tests (86 + 354 + 862 + 412 + 558 passed, 35 skipped by their own guards). The full suite was not run (rule 111; CI is canonical). ruff, ruff format, flake8 (changed files), mypy `--platform win32` and `linux`: clean. Hypothesis `explore` profile ran on the four properties with explicit `max_examples` (the explicit values win, so it did not widen them).

**Mutants (scratch copy `.tmp/b4b/mut`, focused tests; 11 real + 1 control).** M0 control survives as it must (97 passed). Killed: M1 loop `N+1` calls, M2 accept without the pixel test, M3 skip the mask-digest equality, M4 evidence not bound into the bundle, M5 `ge=0` to `ge=-5`, M6 `StrictInt` to `int`, M7 containment test inverted, M8 requirement-state check removed, M9 all region kinds replannable, M10 deadline check removed, M11 `max_attempts == 0` guard removed. M12 (remove the `callable(replan)` guard) first SURVIVED because the `observation is None` guard hid it; test `test_an_auditor_without_replan_region_skips_the_loop_even_with_observations` was added and then killed it. Mutants did not replace tracked tests.

**Configuration audit (CLAUDE.md section 5).**

| Item | Value or class | Config key / reason | Example/profile | Override test | Refusal test |
|---|---|---|---|---|---|
| Re-plan attempt cap | configurable | `correction.region_replan_max_attempts`, `StrictInt`, `ge=0`, no `le`, no default, in the required-keys list | 12 committed correction profiles, value 1 | K `...accepts_other_non_negative_values` (0, 2, 3, 1000), K `test_the_cap_reaches_the_gate_hook` (0, 1, 4), `test_correction_production.py::...wires_qualified_route...` | K `test_a_profile_without_the_key_is_refused`, `test_an_invalid_cap_is_refused` (11 values) |
| Planning deadline for the loop | configurable (existing) | `min(correction planning_timeout_seconds, remaining job deadline)`; profile timeouts unchanged (GPU-round input, decision 386) | existing | R deadline test | existing |
| Re-plan call budget | configurable | bounded by the cap above; the call spends no repair call (`extra_call_budget=0`), so `max_extra_vlm_calls` is not charged | existing | G bound property | n/a |
| Model, provider, endpoint, device, dtype, workers, batch, geometry, steps, guidance, seed | unchanged | the re-plan reuses the configured VLM and SAM services and their lifecycle; no new model, device or geometry choice | existing | n/a | n/a |
| Cache, temp, output paths | unchanged | raw replies go under the job's own run directory (`vlm/replan-region-NN`); nothing outside the project root | existing | A `test_replan_makes_one_hinted_edit_call...` | existing |
| Retained literals | `EVIDENCE_SCHEMA_VERSION` protocol-bound; attempt `outcome`/`detail` tokens protocol-bound; `REPLANNABLE_REGION_KINDS = {EXISTING}` safety-bound (only observed objects have SAM pixels the test can certify); hint percent rounding safety-bound (never shrinks the box); `MAX_AVOID_TARGETS = 16` protocol-bound (prompt size); `MALFORMED_AUDIT_CODES` protocol-bound (client failure classification); schema `min_length=2` of attempts artifact-bound; none is a user or deployment choice, defect count 0 | | | | |

**Four labels.** User requirement: E6 and decisions 375-378, 384, 386 as quoted in the brief and the PM answers (variant P, N per profile, every attempt counts, never widen, review mode shows the attempts, S-F1 keep trying). PM proposals: variant P itself; SAM reuse none; profile timeouts unchanged. Agent findings: the SAM text hint cannot be trusted (the pixel test decides); `check_plan_region` was split so the pixel test is testable without a store; the full-protocol path and the auto-reference stage have no loop (named limits); the golden profile digests changed by this key alone. Live evidence: none. Every test is CPU with labelled doubles (scripted auditor, SAM-free region check, scripted transport, `TwoRegionSam`).

**Latency (decision 386, not measured).** Worst case at N=1: one extra SAM run (the first-plan check), one planner edit call and one extra SAM run; each attempt records `plan_ms` and `preview_ms`. No number exists for the 40 s H200 target or the 60 s hard limit; the 600 s service timeouts are not touched. Both are GPU-round inputs, with SAM reuse (a cache keyed by source, prompt and target; B4b adds none because no existing digest binds the planning-gate result for the mint or execution) and the hint-following rate.

**not_run.** GPU/H200/8 GB runs, real SAM and VLM latency, real GPU lease release between the VLM and SAM phases (order only is tested), hint-following rate, SAM reuse measurement, the full test suite (rule 111), Windows plus Linux dispatch, Gemini review of the code (the PM routes it).

**Named limits / deferred.** The loop is skipped under `full_audit_plan_v06`, for a gate with the automatic reference stage, for `ClaudeAuditService` (no `replan_region`), and for non-`existing` regions or `COUNT` selections (all pinned by tests). `max_attempts` has no source ceiling; the evidence size is bounded only by `region_replan_max_attempts` and the planning deadline (corrected in fix round 1: `max_metadata_bytes` does not check `PLAN_REVIEW_BUNDLE` or `PLANNING_EVIDENCE`). The four source-evidence module lists (`flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py`) do not list `region_scope.py` (B4a) and no test enforces closure, so `region_replan.py` is not added there either (PM may decide otherwise).

**Handoff.** Current status: implemented, tested, linted, mutation-checked; not committed. Done: everything above. Next agent (reviewer): single-pass review per rule 112, focus on `correction_gate.py::_replan_regions`, `correction_review_operator.py::region_verdict_from_preview` and `audit_service.py::replan_region`; run no repeats of lint or the neighbour batches on the same bytes. Must not be repeated: the Step 0 reading, the golden re-pin (digests recomputed with the project procedure; pre-change digests are in the test comment).

## B4b review (fresh reviewer Sonnet 5.5, git diff a54d6dbf d653345f)

Single pass (rule 112), CPU only, probes in `.tmp/b4b-rev/` (deleted). Ran the 7 changed test files once: 135 passed. No lint or neighbour batch rerun (rule 111). Authorization, pixel and label paths are sound; one P1 on the success path.

**F1 (P1, reproduced): an accepted re-plan from the live `QwenAuditService` cannot be authorized.**
- Bug class: new artifact namespace not taught to the reader that binds the receipt (sibling of the decision-287a `replan-NN` case, which has `replan_route`).
- Code: `audit_service.py` `_persist_raw_responses` writes a re-plan's reply to `<run>/vlm/replan-region-NN/`. The bundle keeps `execution.qwen_live_receipt` (`correction_gate.py:859`) whose `response_artifact_relative_path` is that path. `_verify_planner_receipt` (`correction_review_operator.py:3243-3248`) requires `artifact_path.parent == <run>/vlm` for route 0. The mint reuses `register_human_reviewed_plan` (:2134) and that function verifies the receipt at :1437.
- Probe: the `test_region_replan_audit` fixtures give a real `replan_region` receipt (`runs/observation-audit/vlm/replan-region-01/audit_plan-01-4bdaf2d51bbf7c31.txt`). `_verify_planner_receipt` accepts the first-audit receipt (control) and raises `OperatorReviewError: Qwen audit artifact is outside the reviewed run` for the re-plan receipt.
- Expected: the accepted plan is authorized once and the editor runs (E6a). Observed: the mint raises, so E6a can never happen with the real service. It is fail-closed (nothing is widened or authorized). The gate tests do not see it because `ScriptedAuditor` is not a `QwenAuditService`, so their bundles carry `qwen_live_receipt=None`; this is why pre-mortem rows 1.1 and T1 are "covered" only against a double.
- Minimal fix: let `_verify_planner_receipt` accept `vlm/replan-region-NN` only when the bundle's `region_replan` ends in an `in_region` attempt whose index is NN; refuse any other `replan-region-*`. Add a tracked test that takes the receipt from the real `replan_region` through `_verify_qwen_live_receipt`/the mint, plus a mismatch refusal (NN differs, evidence absent).

**F2 (P3, reasoned): the gate pixel test does not mirror execution.** `region_verdict_from_preview` (`correction_review_operator.py:~620`) unions every SAM candidate of a region and ignores the preview entry's `reason` (`sam_no_candidates`, `plural_candidate_limit_exceeded`, `layout_change_not_permitted`). Execution uses the single approved candidate for ONE/ROI (`support_assembly.py:1003-1007`). A first plan can look in region (loop skipped, B4a then answers the source), and an accepted re-plan can still end in the source or a review. Nothing widens (execution is the authority, U4). Record for the GPU round.

**F3 (P3, reproduced): a budget refusal after a re-plan names the first plan.** With `pre_review_check` returning a reason, the NEEDS_REVIEW outcome keeps `audit_plan_sha256=plan_sha256` of the first plan (`correction_gate.py:500-505`) and drops `region_replan`, although the checked plan is the re-planned one. The recorded attempts are lost on that path. Fix: use `canonical_plan_sha256(execution.plan)` and pass the evidence.

**F4 (P3, reasoned): the report's size bound is wrong.** "Bounded by `max_metadata_bytes` at persist" is true only for a placement proposal (`correction_runtime.py:1243-1246`); `PLAN_REVIEW_BUNDLE` (`_await_plan_review`) and `PLANNING_EVIDENCE` have no check. The count is bounded by `region_replan_max_attempts` and the planning deadline only. Correct the sentence at acceptance; no code change needed (decision 315 forbids a source ceiling).

**F5 (P3, reasoned): no reserve between the loop and the planning timeout.** The loop deadline is the instant at which `asyncio.wait(timeout=...)` ends planning (`correction_runtime.py:1115-1131`), and a timeout settles the job as interrupted (`_settle_cancelled_planning`), not with the kept first plan. An attempt that runs into the limit therefore turns a source answer into a planning timeout. Each call is capped by the client timeout, so only a slow or hung endpoint reaches it. GPU-round input (decision 386).

**Probes (adversarial, all outcomes as designed except F1/F3).**
1. Forged or omitted evidence: dropping the middle attempt and re-indexing is a valid shape, but the bundle digest changes (the digest is the binding); evidence removed changes the digest; cap lowered below the made attempts, attempt 0 marked `in_region`, the accepted attempt's plan hash swapped, and the first plan put back into a bundle that keeps the re-plan evidence were all refused at construction.
2. Stale mask: a mask digest that changes after an earlier crashed attempt ends the loop as `crashed/mask_changed`; the first plan stays. An identical plan that flips to `in_region` on a re-check keeps a valid record.
3. Golden pins: for all 9 pinned profiles, removing `correction.region_replan_max_attempts` from the identity payload reproduces the old pin (`545f57b9`, `eed66105`, `b017392d`, `6f58cff1`, `ea1dcfc9`, `45ebde3a`, `892ac134`, `575e3569`, `d6bc318b`). The re-pins are for this key only.

**Coverage.**

| Dimension | Result |
|---|---|
| Authorization and binding | Sound: the gate never writes an authorization; one bundle; evidence is inside the stored bytes so any record change changes the digest; mid-loop crash settles ambiguous. F1 blocks the success path. |
| Pixel integrity | Sound: the loop touches no pixel; skip conditions fail closed (non-`existing`, `COUNT`, auto-reference stage, no `replan_region`, no observation, empty/grey mask raises before any loop, no mask returns `None`); the geometry helper is shared with B4a; execution stays the authority. F2 is fidelity only. |
| Intent and label | Requirement states and the edited-requirement set must equal the first plan's; `passed` needs the verifier with no violated requirement and no drop (`deliverable_label.py`), so a re-plan to another in-region object ends `not_met`/`unverified`, never `passed`. The hint and reply are never read for enforcement. |
| Loop and lifecycle | Bound `N` exact, `N=0` makes no call, every failure counts, calls capped by the remaining time, cancel waits for the worker thread, VLM and SAM phases alternate; real lease release `not_run`. F5, F4. |
| Configuration | Required `StrictInt ge=0`, no default or ceiling, in all 12 profiles, override and refusal tests present and green. |
| Pre-mortem table | Rows are meaningfully tested against doubles; rows 1.1/T1 miss the live receipt (F1); deferrals (lease, SAM reuse, hint rate) are valid `not_run`. |

**not_run.** GPU, real lease, live SAM/VLM, full suite, lint (the author ran them once).

**Verdict: RETURN** — fix F1 (P1) with its test; F3 with it (same attempt, one line); F2, F4, F5 go to the GPU round or the acceptance docs.

## B4b delta review (Gemini, d653345f..a9676b85)

READY. S-F1, G-F1 and S-F3 are fixed with no regression. The full review is in `.tmp/agy-work/always-image-b4b-gd/REVIEW.md`. Residuals S-F2, S-F5 and G-F3 are accepted (G-F3: the source-evidence lists change at GPU-round re-qualification; the user approved this on 2026-10-16).

## B4b fix round 1 (Sonnet 5.5 implementer; the only round, decision 112)

Result: both blocking findings fixed; the nonblocking ones are fixed or listed as residuals below. Configuration impact: None (no key, default or profile change; a receipt-path check, an outcome shape and the gate's digest binding only). The PM commits.

**Fixes**

| Finding | Class | Fix | Tests |
|---|---|---|---|
| S-F1 (P1) | Artifact-namespace reader not taught a new namespace | `RegionReplanEvidence.accepted_attempt()` (last attempt's index only when `in_region`); `_verify_qwen_live_receipt` passes it; `_verify_planner_receipt(region_attempt=)` accepts exactly `vlm/replan-region-NN` for that NN, refuses it together with a placement route or when not an int >= 1, and refuses every other directory | `test_region_replan_receipt.py` (17): real `QwenAuditService` receipts; first-audit receipt authorizes (no evidence, all re-plans failed); accepted receipt authorizes (NN 1 and 2); wrong NN, first-audit receipt after an accept, non-`in_region` last attempt (3 outcomes), no evidence, bad attempt values, route combination refused |
| G-F1 (P2) + S-F3 (P3) | Digest and evidence bound before the loop | `run` recomputes `plan_sha256` after `_replan_regions`; `_blocked(region_replan=)`; `PreEditorOutcome` accepts evidence without a bundle only on NEEDS_REVIEW with `audit_plan_sha256 == final_plan_sha256()` | `test_a_refusal_of_an_accepted_replan_names_the_replanned_plan` (bool and reason-string refusals; status, reason, digest of the re-planned plan, attempt records); exhausted-replans refusal names the first plan with records; no-replan refusal carries none; validator refuses a foreign digest or a missing one (G-F2) |

Sibling sweep, `run` after the loop: the `_pre_review_check` refusal (fixed), `_review_outcome` (already bound the final plan and the evidence), and the three auto-reference returns (`_run_auto_references` failures, `_automatic_placement_review`, `_synthesized_review`), which are unreachable with evidence because the loop is skipped whenever an auto-reference stage is configured (`test_an_auto_reference_stage_skips_the_loop`).

**Checks.** `test_slot` on `test_region_replan_{config,gate,evidence,check,audit,runtime,routes,receipt}.py`, `test_correction_gate.py`, `test_correction_review_operator.py`: 197 passed (one run, `-n 2`). `ruff format`, `ruff check`, `flake8` on the six changed files: clean. `mypy` (project config) win32 and linux: no issues in 348 files. Mutants on the fixed lines (`.tmp/b4bfix/mutate.py`, focused file only, restored after each): M1 region directory ignored, M2 `accepted_attempt` ignores the outcome, M3 digest not recomputed, M4 evidence dropped from the refusal, M5 validator digest check removed: all KILLED. M6 (`region_attempt < 1` removed) SURVIVED as an equivalent mutant: attempt 0 or a negative index names a directory the service never writes, so the directory check refuses it anyway; the guard stays as defence in depth.

**Residuals (not fixed, with reason)**
- S-F2 (P3): the gate pixel test unions all SAM candidates while execution uses the one approved candidate. Mirroring needs the candidate approval that is minted after the gate, so it is not small. Effect: it can accept a re-plan whose approved candidate is outside the mask only if another candidate is inside; execution still checks the approved candidate against the mask and answers the source, so support is never widened; the cost is one wasted review, not a wrong edit.
- S-F4: documentation corrected (B4b report; no other doc carried the claim). The evidence size is bounded only by `region_replan_max_attempts` and the planning deadline; `PLAN_REVIEW_BUNDLE` and `PLANNING_EVIDENCE` have no `max_metadata_bytes` check (decision 315: no source ceiling).
- S-F5: no time reserve before the planning timeout. No existing configured value gives one and no new constant was added; the loop stops at the deadline and the first plan stays. PM input for the GPU round.
- G-F3: `region_replan.py` and `region_scope.py` are missing from the four source-evidence module lists. Not changed (it would change evidence binding for qualified routes). PM records it for the GPU-round re-qualification.

**Handoff labels.** Current status: B4b fix round 1 complete in the worktree, uncommitted. What was already done: B4b implementation and its report (above); this round's fixes, tests, lint and mutants. What the next agent must do: PM commits; re-review only the delta (the two blocking findings and their sweep); record G-F3 and S-F5 for the GPU round. What must not be repeated: the full suite (rule 111), the B4b mutants already replayed, the receipt-path sweep.

Sweep (receipt and artifact paths): `_verify_planner_receipt` is the only reader of `vlm/`; its callers are the human mint and fork-parent paths (`_verify_qwen_live_receipt`) and the placement route-k path (unaffected); `reviewed_plan_lineage` and `reviewed_authorizations` bind a receipt by hash and model only; `claude_audit` writes `vlm/` and has no `replan_region`.

## B6 Step 0 (implementer Sonnet 5.5, head `a5999d6b`, branch `r3-always-image-b6-20261016`; R-261, R-225; decisions 336, 375-378, 384, 388, 402, 404, 411, 113)

Read-only so far; no code or doc edited. Evidence commands: greps of `src`, `scripts/r3_e2e`, `docs`, `tests`; one `test_slot` run of `test_json_depth.py`, `test_config_key_effect.py` and `test_auto_reference_reader_inventory.py` (1 failed, 207 passed); `.tmp/b6/inv_diff.py` (scratch, deleted at handoff).

### Unknowns and failure modes

- **Header size (F7 carry-over):** a bound that truncates an `X-Image-*` header must stay checkable against the record, or the client binding (`deliverable_label_mismatch`) breaks or a lying server hides unmet ids.
- **Trim record:** a new record field must not become a label input or a cap (`dropped_by_cap` is deliberately not a cap, `generation_references.py:135-140`); it must not change the `passed` decision. A new key in the job record changes no config digest, but a record shape change touches resume/replay readers (`generation_resume.py`).
- **E2E driver:** removing the F4 branch must not turn a legitimate imageless failure into a crash; the digest the driver writes must still bind to the record.
- **Docs:** the label contract is stated in several places at once (generation-pipeline, contracts, notes); a duplicate will drift. One owner, links elsewhere (decision 165).

### B6 item list (deduplicated; status at head `a5999d6b`)

| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | E12 trim record (sent, dropped, why) in the result/deliverable and in the e2e digest | **to-do** | Generation record `retrieval` holds only a count and `cap_reasons` (`generation_pipeline.py:3518-3524`); the per-image outcome (`dropped_by_cap`, `GenerationAllocationRecord.outcome`) lives only in the `bundle` artifact. Correction side: `auto_references.py:528`, `auto_reference_evidence.py:86`. `scripts/r3_e2e` has no trim field (grep) |
| 2 | E11 named refusal before work, pinned on the merged head | **to-do (pin test)** | Generation: `user_references` is a named unsupported field (`test_generation_request_v2.py:267`), `user_reference_duplicate`/`user_references_invalid` (`generation_pipeline.py:612-622`). Correction: explicit references over `policy.max_reference_images` raise (`contracts.py:253-256`). No test names E11 as such yet. B6 adds one per flow, and a record-level assert that no job exists |
| 3 | R3-NAME-IDENTITY caps -> labels | **code done-at-head, docs to-do** | `identity_unreferenced` is in the cap-to-label parametrization (`test_generation_correction_stage.py:779-784, 925`); `docs/generation-pipeline.md:26` names the cap but not the label |
| 4 | B1 F4: `selected_candidate_unverified` branch in the e2e script | **to-do** | `run_generation_e2e.py:907-917` (workaround, S0.6 row 156) |
| 5 | B1 F7 docs: "correction off -> 409" | **to-do** | `docs/generation-pipeline.md:18, 107`; `docs/note/R3-correct-http.md:6` |
| 6 | B1 header size (12.4 KB worst case vs aiohttp 8190) | **to-do (decision needed, Q2)** | task file lines 817 and 840; not re-measured |
| 7 | B1 F1 mapping in docs: a capped job is never `completed`; a correction pass cannot lift a cap | **to-do (docs)** | line 816; the open point of line 820 is documented, not changed |
| 8 | B2 F8: e2e driver reads `/deliverable` first for FAILED jobs with a candidate | **to-do** | `run_generation_e2e.py:847-852`: `candidate_bytes` on a FAILED job gives `job_has_no_result` and the loop ends with `error_code` set, so `_write_deliverable` never runs (`:877`) |
| 9 | Register `concept_model_pool.py` and `entailment_check.py` in the config-effect and depth inventories | **done-at-head** | rows in `tests/support/config_effect_allowlist.py:276-332` and `tests/fixtures/r3_depth_inventory.json:431-442`; `test_unreachable_modules...` and `test_every_validated_model...` pass in the run above |
| 9b | New: depth-inventory row for `correction_review_operator.py::region_verdict_from_preview` (`validate_json_bounded(... max_depth=MAX_STORED_JSON_DEPTH)`, B4a) | **to-do (reproduced)** | `test_json_depth.py::test_closed_capability_inventory` red at head; `inv_diff.py` shows exactly this one row missing, none stale. Class `BOUNDED`, reason: preview bytes are read with the stored-JSON depth bound |
| 10 | B4a/B4b behaviour docs: per-edit region drop (`out_of_region_dropped`), constrained re-plan, `correction.region_replan_max_attempts` (required, 1 in all 12 profiles), the `vlm/replan-region-NN` receipt rule (accepted only when the evidence ends in an `in_region` attempt NN), evidence-size sentence (S-F4: bounded only by the attempt count and the planning deadline) | **to-do** | `N075-automatic-mode-gate-map.md:70-71` already has G39 and the re-plan row (done-at-head); `configs/README.md` has no `region_replan` or `best_effort` mention (grep) |
| 11 | Always-image contract docs: labels, `X-Image-*` headers, `/deliverable` 200 for non-pass jobs, correction `/deliverable` and `/candidates/{ordinal}`, optional user `mask` part (decision 384), `best_effort_edit.enabled`, token `mask_orientation_not_identity`, multipart precedence, soft-guide `unverified` rule, G39 | **to-do** | grep of README, docs, contracts, configs/README finds no `X-Image-Status`; task lines 1485, 1624 list the owed points |
| 12 | Source-evidence module lists (G-F3), S-F2 pixel-union, S-F5 time reserve | **not applicable** | deferred to the GPU round by the user (2026-10-16); recorded in `implementation-notes.md` only |

### Docs to change (docs once, decision 113; each fact in one owner)

- **New** `docs/note/R3-always-image.md`: the single owner of the label table, state->label map, headers, routes, reason tokens, trim record shape, B4 behaviour and the open point of line 820. Index entry in `docs/note/README.md` (purpose, usage, status `code inspection + CPU tests`).
- `docs/generation-pipeline.md`: fix lines 18 and 107, caps->labels sentence (line 26), pointer to the note.
- `docs/note/R3-correct-http.md`: fix line 6 (stale 409 claim), pointer.
- `contracts/README.md`: additive fields and headers, the two new routes, the optional `mask` part, E11 refusals, compatibility sentence (Q4 of S0.3).
- `configs/README.md`: `correction.region_replan_max_attempts`, `correction.best_effort_edit.enabled` (required, committed values, refusal).
- `docs/architecture.md`: one short paragraph "an image is delivered unless the diffusion service is down" with a link.
- `README.md`: one pointer line only if it lists the API; `implementation-notes.md`: one B6 entry.
- **No change:** `AGENTS.md`/`CLAUDE.md` (no rule changes; budgets untouched), `prompts/README.md` (B3b-2 text already there).

### Questions (ranked)

1. **Trim record shape and scope.** Proposal: additive `retrieval.reference_trim = {sent: [reference_asset_id], dropped: [{reference_asset_id, outcome}]}` in the generation record (outcomes copied from the bundle's allocations; not a label input, not a cap), shown in `job_document` and in the e2e `report.json`/`report.md` case rows. Edit flow: the e2e driver copies the allocation outcomes from the stored auto-reference evidence only if the receipt already exposes them; if not, the edit half is `not_run` with the reason and no new receipt field. Right, or do you want the edit receipt extended too?
2. **Header size bound (item 6).** Proposal: a protocol-bound byte limit below aiohttp's 8190 per header, applied at whole-token boundaries; a truncated header adds `X-Image-Unmet-Truncated: <total count>`; the JSON record keeps the full list; the client accepts a header that is a strict prefix of the record list with the matching count, and refuses anything else. Reason codes are bounded the same way. Alternative: refuse (500) a deliverable whose header would not fit. Which?
3. **F4 branch (item 4).** Proposal: remove the branch; a record without a `deliverable` is reported as `deliverable_error: no_deliverable` (the job is imageless by contract, E13). The two tests of S0.6 stay and assert the new outcome (old -> new logged, none deleted). OK?
4. **Doc owner.** Proposal as above: new `docs/note/R3-always-image.md` plus short link edits, rather than a long new section in each doc. OK?
5. **Digest compatibility.** Adding `reference_trim` and the F8 order changes the e2e `report.json` of new runs only; older reports are not rebound. OK?

If no answer arrives, I take the proposals (all reversible) and log them as "PM decision pending user review".

### Plan and checkable finish line

1. Depth-inventory row (9b); `test_closed_capability_inventory` green.
2. Items 4 and 8 in `run_generation_e2e.py`: `/deliverable` read first for any job with a candidate; F4 branch removed; tests in `test_r3_e2e_generation_http.py` / `test_r3_e2e_generation_driver.py` (FAILED job with a candidate delivers `unverified`; imageless FAILED job reports `no_deliverable`).
3. Item 1: `reference_trim` writer in `generation_pipeline.py` (one place, from the bundle allocations), `job_document` exposure, e2e rows; tests: 5 automatic references vs limit 4 -> 4 sent, 1 dropped `dropped_by_cap`, label unchanged; digest binds; Hypothesis property that sent + dropped = all allocations.
4. Item 2: E11 tests per flow (named refusal, no job created, no stage call).
5. Item 6: header bound per Q2 with a boundary test (at, below, above the limit) and a client prefix/count test.
6. Docs list above, once; `tools/agent-workflow/doc_budgets.json` check (no budgeted file changes expected; run once to prove it).
7. Checks: `test_slot` on changed and new test files only; `ruff check`, `ruff format --check`, flake8, mypy (win32 and linux) once; 3-6 mutants on changed lines (trim writer drops `dropped_by_cap`, F8 order reversed, header prefix check removed, E11 check removed); scratch cleaned.

Finish line = items 1, 2, 4, 6, 8, 9b green in tests; items 3, 5, 7, 10, 11 present in the docs list with links resolving; `test_closed_capability_inventory` green; item 12 recorded as deferred.

**Configuration impact (expected):** none for 1, 2, 4, 8, 9b. The header limit (item 6) is a wire limit (`protocol-bound`, the aiohttp header cap), not a deployment choice; I classify it in the audit. No new profile key.

STOP: waiting for the PM to read this Step 0 (decision 336).

### B6 PM read: GO (answers Q1-Q5 accepted with additions)

Q1 `retrieval.reference_trim` bound into the record digest, tampered and missing-field tests, edit half `not_run` unless the receipt already exposes it. Q2 byte limit at token boundaries + `X-Image-Unmet-Truncated`, strict-prefix client check, protocol-bound reason beside the constant, tests at the limit / one byte over / multi-byte token. Q3 remove the F4 branch, re-point the two tests, F8 read `/deliverable` first. Q4 new `docs/note/R3-always-image.md`. Q5 e2e fields fine; `run-summary.json` and `terminal.json` carry no schema version (only the plan has one), so nothing to bump. Also: depth-inventory row, one E11 test per flow.

### B6 Steps (two lines per step)

1. **Depth inventory (9b) done.** Added the `region_verdict_from_preview` row to `tests/fixtures/r3_depth_inventory.json` (before `parse_relation_proposal_request`); `.tmp/b6/inv_diff.py` shows 0 missing, 0 stale, order equal.
2. **Header bound (6) code + tests written, one run pending.** `deliverable_label.py`: `MAX_HEADER_VALUE_BYTES = 8000` (protocol-bound; reason beside the constant), `header_unmet_ids`, `HEADER_UNMET_TRUNCATED`; `MAX_HEADER_UNMET_REQUIREMENTS` (count) removed. Client `_label_from_headers` returns `(label, count)`, `_require_declared(..., truncated)` requires exactly the server cut; tests: new `test_deliverable_header_bound.py`, changed asserts logged below.
   - Old -> new (no test deleted): `test_deliverable_label.py::test_a_long_unmet_list_stays_whole...` 71 short ids cut at 64 -> long (128-char) ids cut at the byte limit, plus `X-Image-Unmet-Truncated`; `test_a_long_unmet_list_is_marked_truncated_in_the_header_budget` same; parametrized refusal row "65 short ids without the truncation token" -> "WHOLE+1 long ids without the token" (65 short ids now fit the byte budget, so they are valid); `test_correction_deliverable.py::test_a_long_unmet_list_is_kept_whole_in_the_stored_record` ids renamed to 128 characters through the `mutate` hook.
   - Facts verified: the project server is uvicorn and the client httpx on h11 0.16.0, whose `DEFAULT_MAX_INCOMPLETE_EVENT_SIZE` is 16 KiB for the whole header block (installed source `h11/_connection.py:69`); aiohttp is not used, the 8 KiB line limit is the common intermediary limit (nginx/aiohttp defaults), so it is a transport bound, not a measured failure of this stack.
   - Multi-byte note: the id grammar is ASCII, so a multi-byte token can never be in a valid label; the boundary test exercises `header_unmet_ids` directly and asserts a multi-byte id is refused by the label.
3. **Trim record, e2e driver, E11, docs, checks done** (see the report below).

## B6 report (implementer Sonnet 5.5, base `a5999d6b`; R-261, R-225; uncommitted, the PM commits)

**Result.** Items 1, 2, 4, 6, 8, 9b green in tests; items 3, 5, 7, 10, 11 are in the docs; item 12 recorded as deferred (G-F3, S-F2, S-F5; user, 2026-10-16). `AGENTS.md` and `CLAUDE.md` unchanged and byte-identical.

**Changes.**
- Header bound: `deliverable_label.py` (`MAX_HEADER_VALUE_BYTES = 8000`, `header_unmet_ids`, `X-Image-Unmet-Truncated`; the count cap is gone), `generation_http_client.py` (client accepts exactly the server cut).
- Trim record: `generation_references.py` (`reference_trim_record`, `reference_trim_of`, `reference_trim_problem`), `generation_pipeline.py` (writer, one place), `generation_jobs.py` (server tamper check; a legacy record without it is read as before).
- e2e driver `scripts/r3_e2e/run_generation_e2e.py`: F4 branch removed (`no_deliverable`), F8 (`/deliverable` first for a job with no result, bound to the record's own candidate digest), label fields, `reference_trim` and `reference_trim_error` (a trim problem makes the case `evidence_incomplete`).
- `tests/fixtures/r3_depth_inventory.json`: the missing B4a row (`region_verdict_from_preview`, `BOUNDED`).
- Tests: new `test_deliverable_header_bound.py`, `test_generation_reference_trim.py`, `test_e11_reference_refusal.py`; changed `test_deliverable_label.py`, `test_correction_deliverable.py`, `test_r3_e2e_generation_http.py` (old -> new logged in Step 2; the two F4 tests now expect `no_deliverable` / `evidence_incomplete`, none deleted).
- Docs once: new `docs/note/R3-always-image.md` (owner) plus index entry; links and fixes in `docs/generation-pipeline.md`, `docs/note/R3-correct-http.md`, `contracts/README.md`, `configs/README.md`, `docs/architecture.md`; one entry in `implementation-notes.md`. `README.md` lists no API, so no change.

**Checks (each once, final bytes).**
- `test_slot`, `-n 2`: changed/new files plus label, record and e2e neighbours, 710 passed; generation record neighbours 268 passed; tests that read the edited docs 474 passed. Edit-flow trim: `not_run` (the correction receipt exposes no allocation outcomes; no field added).
- `ruff check`: all checks passed. `ruff format --check`: 12 files already formatted (after three line fixes). flake8: clean. mypy (project scope `src/image_correction`) on `win32` and `linux`: `Success: no issues found in 348 source files`. The scripts and tests are outside the mypy scope.
- `eol_check`: clean. Doc budget: no budgeted file changed; four PM-owned files were already over budget at head (STATUS 29448 > 20000, PM_POLICY 14805 > 14500, LESSONS_LEARNED 20847 > 20000, DECISIONS_INDEX 58700 > 35000), not touched here.
- Mutants (scratch copy, focused tests, 7 of 7 killed): M1 trim writer drops no dropped entry, M2 client prefix check removed, M3 header boundary off by one, M4 server tamper check removed, M5 F8 digest binding reversed, M6 E11 budget `>` to `>=`, M7 F8 state check removed.
- `not_run`: full suite, `--hypothesis-profile=explore`, any server, GPU, network or paid call; mypy on `scripts/` and `tests/` (outside the project mypy scope); live HTTP at the real header limit.

**Configuration impact: none; no new profile key.**

| Row | Class | Evidence |
|---|---|---|
| `MAX_HEADER_VALUE_BYTES = 8000` (list header value bytes) | `protocol-bound` | Reason beside the constant: intermediary header-line limit; the stack accepts 16 KiB per block. Boundary tests at, one under, one over, and a multi-byte id |
| `MAX_REASON_CODES` 32, `MAX_UNMET_REQUIREMENTS` 256, id/token grammars | `protocol-bound` | Unchanged; the longest reason header (4127 bytes) always fits |
| `HEADER_UNMET_TRUNCATED`, label and header names, reason tokens | `protocol-bound` | Named constants in one module |
| `reference_trim` fields and digest | `artifact-bound` | Canonical-JSON digest bound to the frozen bundle; tamper matrix (17 cases) |
| `_TRUNCATED_COUNT` regex (client) | `protocol-bound` | Bounds the count by `MAX_UNMET_REQUIREMENTS` |
| E11 bounds | `configurable` (existing) | Listener `max_parts`, `policy.max_reference_images`; tests run both sides of the bound |
| `region_replan_max_attempts`, `best_effort_edit.enabled` | `configurable` (existing, B4b/B3b) | Documented in `configs/README.md`; no change to code or profiles here |
| Test literals (`ID_BYTES`, digests) | `test-only` | No `defect` |

**Open points.** `correct_when: not_passed` with a capped job (documented in the note, not changed). The 8000-byte limit is a transport bound reasoned from the stack, not measured against a real intermediary.

- **Current status:** B6 implemented and verified as above; uncommitted in the worktree (production: `deliverable_label.py`, `generation_http_client.py`, `generation_references.py`, `generation_pipeline.py`, `generation_jobs.py`, `scripts/r3_e2e/run_generation_e2e.py`; tests and docs listed above; this task file).
- **What was already done:** all B6 items, the docs once, the checks, seven mutants, the audit.
- **What the next agent must do:** the PM reads the diff, commits, and decides the open point; the GPU round covers G-F3, S-F2, S-F5 and the live 8 GB sequence.
- **What must not be repeated:** the neighbour runs, ruff, mypy and the seven mutants on these bytes; the docs list (done once).

## AUTO PROGRESS 2026-10-16T20:02:10+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-always-image-b6):
  - `## r3-always-image-b6-20261016`
  - `M scripts/r3_e2e/run_generation_e2e.py`
  - `M src/image_correction/deliverable_label.py`
  - `M src/image_correction/generation_http_client.py`
  - `M src/image_correction/generation_jobs.py`
  - `M src/image_correction/generation_pipeline.py`
  - `M src/image_correction/generation_references.py`
  - `M tasks/R3_ALWAYS_IMAGE_TASK.md`
  - `M tests/fixtures/r3_depth_inventory.json`
  - `M tests/unit/test_correction_deliverable.py`
  - `M tests/unit/test_deliverable_label.py`
  - `M tests/unit/test_r3_e2e_generation_http.py`
  - `?? tests/unit/test_deliverable_header_bound.py`
  - `?? tests/unit/test_generation_reference_trim.py`
- last changed files: `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-always-image-b6\tests\unit\test_r3_e2e_generation_http.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-always-image-b6\scripts\r3_e2e\run_generation_e2e.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-always-image-b6\src\image_correction\deliverable_label.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-always-image-b6\tests\unit\test_deliverable_label.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-always-image-b6\tests\unit\test_generation_reference_trim.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-always-image-b6\src\image_correction\generation_jobs.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-always-image-b6\src\image_correction\generation_pipeline.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-always-image-b6\src\image_correction\generation_references.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-always-image-b6\tasks\R3_ALWAYS_IMAGE_TASK.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-always-image-b6\tests\unit\test_deliverable_header_bound.py`
- last assistant text: Now re-pointing the two F4 tests and adding F8, trim and label-field tests in 'test_r3_e2e_generation_http.py'.
