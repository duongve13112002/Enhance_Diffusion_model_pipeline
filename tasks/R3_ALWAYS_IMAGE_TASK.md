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

- **Q1 (optional user `mask` part):** product question, on the user's approval board. Until answered: build nothing that needs it. B3b/B4 wait for the answer; without a mask E8 returns `not_edited` and E6 covers only the permission flags plus placement authority.
- **Q2:** yes. Decision 375 says an image reaches the user unless the diffusion service is down. A failed job with a store-verified candidate also delivers it, labelled `unverified` + failure reason; `cancelled` stays imageless. PM decision pending user review (STATUS).
- **Q3:** yes, rank by label and keep the generation candidate on a tie; both digests recorded. PM decision pending user review.
- **Q4:** yes, additive fields and headers, no new route version, `/deliverable` 200 for non-pass jobs documented. PM decision.
- **Q5:** yes, the pipeline-never-writes-outside reading; E7/E10 drift labelled `unverified`, never `passed` (consistent with 378 Q1/Q4). PM decision.
- The five "PM decisions taken here" are accepted.
- **Order:** R3-REQUEST-V2 is merged into the batch (`b35a3fef`) and this branch now contains it. B3a starts first (fresh session). B1/B2 start after R3-NAME-IDENTITY merges. Then B5, then B3b/B4 after Q1, then B6. Each batch is one fresh session, its own review, and the PM commits.

## Run limit

Implementation after the PM reads Step 0. Targeted tests only; full suite on CI. No GPU, no paid calls.
