# R3 project audit, 1006 and 1008

**In progress.** No new images, paid calls, provider access or hardware qualification. R-005, R-070, R-090, R-117, R-187, R-188, R-196, R-206, R-210, R-218, R-235, R-242, R-249, R-250, R-258, R-260, R-261, R-262, R-267. [Status](STATUS.md) and [L40S evidence](R3_L40S_READINESS.md).

## Scope and checks

Use the current decisions and trace actual call sites before classifying a finding. Check PM practice and project-local memory, operational choices in code, and delivery against user intent. Record policy, implementation and measured outcomes separately. Close with a verified disposition per blocker and one independent review. No per-image tuning. Audit work is read-only except reports and local handoff corrections. Product repairs have separate scopes and checks.

At 878b5540, `git ls-tree -r --name-only` lists 520 files under src, 143 scripts, 257 configs, 1,533 tests and fixtures, 199 tools, three GitHub files, six contracts, 27 prompts and 202 docs. Counts describe the inventory. Review is by call path and existing inventories, with targeted source inspection. Historical entries are [archived](archive/STATUS-before-1041.md). No private images, credentials, live ledgers, personal environment history or unrelated local profiles are included.

## PM and workflow

- Six commits after b4f27105 through 878b5540 have no attribution trailers. AGENTS and CLAUDE matched byte for byte. Checked native routing, single-task review, task ownership, times, run scopes and placement of local artifacts against the active rules and seven selected project-local handoff, routing and schedule records. The legacy agent launcher remains supported. Only native Codex was assigned during this work.
- The live continuation still said window 1038 could open after it had closed. Archived the prior local note and corrected it. Both 1035 and 1038 are closed. Reopening requires a distinct authorization. No evidence of a new call based on the stale note.
- Automatic cleanup review rejected several scoped scratch removals. Kept the affected trees and recorded ownership in the PM tracker. Other worktrees with uncommitted changes are retained when Git refuses ordinary removal. No force removal.
- Current records cannot certify every historical worker's private session or cache state. Old status markers alone do not establish outstanding consent, a defect or a fix.

## Research evidence

| Question | Evidence | Method | Finding | Status |
|---|---|---|---|---|
| T93 F1 and the earlier hold | [C4a](R3_T93_RATCHET_EVIDENCE_C4a.md) rows 96–99, `test_ui/settings.py` lines 102–133, `generation_registry.py` and `contracts.py` | Source and recorded decisions | The UI now applies the consuming generator ID grammar and the same aspect and size patterns. The edit provider ID uses RegistryId. The wider redundant lengths do not expand those grammars. Historical F2 was followed by decision 744. | No active narrower cap found on these four fields |
| Escalation policy | Requirements 236, 240, 243 and decisions 1011, 1015 and 1025 | Document inspection | Earlier escalation rows are explicitly historical. Legacy mirrors must agree with the selected role. | No authority to substitute another model |
| Evidence retrieval | Supervised host runner and separate remote teardown | Source trace | The planned three completed cohorts alone require at least 369 JSON files. See [evidence volume](R3_L40S_READINESS.md#evidence-volume). | [Supervised collection](R3_L40S_READINESS.md#supervised-evidence-collection) passed focused review. Remote throughput unmeasured. |

## What failed in the last live evaluation

The [30-case run](../docs/note/R3-flux-ref-laptop.md#laptop-outcomes-at-ee10dc31-dec-20-2026) failed the end-to-end gate. No case passed every required stage. This does not measure a 100% rendering failure rate.

- **Before diffusion.** Seventeen of 18 submitted edits stopped before FLUX. Two failed size checks, four stopped at planning or binding, five at scope or attribute checks, three at placement and three at segmentation. In R07 the system treated visible wheels as a violation of an instruction to keep them. The records do not isolate planner, segmentation model and orchestration contributions for every stop.
- **Rendering.** All 16 executed generations received the original prompt. G01 has four eggs where five were requested. The paired ImageGen output has five. Sampling and geometry differed. One successful edit stage in X04 cannot establish general editing quality.
- **Verification.** G05 contains the requested two coffees and one cake despite an uncertain verdict. A missing verification remains distinct from a visibly wrong result.

[1040](R3_DISPATCH_PLAN.md) addressed upstream causes on CPU. Its effect on these live rates remains unmeasured. Keep the baseline frozen and track dispatch, visible fidelity and verified completion separately.

## Product findings

| ID | Priority | Trigger and evidence | Disposition |
|---|---|---|---|
| PA-1 | P1 | `generation_pipeline_runtime._prepare_prompt` passes data to an optional role whose cloud policy may exceed the job grant. Reference OCR and candidate leak OCR can also lose the provenance of a reference before consumption. | Three synthetic tests reproduced a rewrite reservation and call with a denied job, an OCR reader invoked on a denied reference and an unwarranted pass after processing a sample with no matching grant. No external call was made. Check all seven affected boundaries against the selected roles. |
| PA-2 | P2 | `generation_acceptance.check_image_candidate_leak` compares candidate OCR against the prompt and references without a supplied-canvas baseline. Text present in both the original and a style sample can be misattributed to copying. | Verify source preservation separately from introduced copies under R-262. Identical words alone cannot settle the origin of a second occurrence. |
| PA-3 | P2 | On the typed `input_image` route, `GenerationPipelineService._resolve`, `_check_cloud_budget`, `_preflight_request_images` and retrieval consult generator-only limits. A supplied image becomes the candidate without a generator call. | Check the actual receiving editor, store and verifier constraints. This can explain an avoidable refusal. No attribution to a particular laptop case yet. |
| PA-4 | P2 | The UI can use a raw success flag to continue to editing even if the accompanying label renders as unknown. The adapter and view then disagree on eligibility. | Apply the same stage outcome to source selection and display. Keep the delivered generation evidence and the verified-pass policy in R3_TEST_UI_TASK.md line 175. |
| PA-5 | P3 | The generation, retrieval and configuration guides still described retired script and digit restrictions. | Updated the three guides from `generation_keyword_gate._refusal`, the config validator, `test_generation_keyword_scripts.py` and `test_generation_retrieval_config.py`. Existing controls cover numeric and mixed-script names and rejected retired keys. No new parser or model behavior. |

### UI eligibility check

The PM updated only `test_ui/runs.py` and `test_test_ui_app.py`. No new operational setting. The shared pass label, stored evidence and skip reason are protocol-bound. The malformed row examples are test-only. Keep path and digest checks on adoption. The Windows app suite passed 99 tests with one unavailable symlink skip. A separate explicit mypy check of the tests exposed a dynamically loaded driver's untyped return. The helper now asserts the expected result type. Its targeted test, scoped mypy and Ruff passed. All three isolated changes to the predicate were detected by the positive and contradictory-label tests. No UI service or generator ran live.

## Configuration audit

| Value | Key | Validation | Profile | Tests | Class |
|---|---|---|---|---|---|
| None introduced by this audit | None | No runtime choice or deployment change | Existing tracked profiles | Source and document checks only. Implementation tests belong to each repair. | No retained runtime literal |

## Handoff

- **Current status** Stable product review complete. PA-4 passed independent review, PA-5 guides corrected. PA-1 to PA-3 open. No rental readiness claim.
- **What was already done** PM reconciled 36 historical status rows, checked selected workflow records and traced the host transfer boundary.
- **What the next agent must do** Confirm PA-1 to PA-3 repairs with separate controls for consent, source preservation and actual editor eligibility. Review later integration deltas.
- **What must not be repeated** Historical paid windows, case-specific laptop changes or prior rejected cleanup.
