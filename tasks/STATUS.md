# Status and audit

One file for the project state and the audit findings (decision 1229). Update it in place after every task and every audit; never create a second report file. Rules: [AGENTS.md](../AGENTS.md). Decisions: [DECISIONS_INDEX.md](DECISIONS_INDEX.md). Requirements: [REQUIREMENTS.md](REQUIREMENTS.md). The status file before this audit: [archive](archive/STATUS_R3_2026-12-31-pre-audit.md) (reference only).

## 1. Updated and conclusion

**Updated 2027-01-01 22:20 ICT** (new PM session since 09:00; the audit below is of 2026-12-31). State 22:20: GitHub main = bddd1e2f (batch 4 with the merged pull request 1, green 17:40); GitHub branch = 187b44bd (T64 slice G, CI batch 5 red: 129 cases in 19 files, cause = the PM pushed slice G after direct tests only). Local and not pushed: 22145301 (repair 1 of the slice G consumers), 3a6366bc (T64 slice A, review PASS), a673acb5 (repair 2 of the hosted editors, review PASS). T64 slice E is merged by hand onto slice A in a worktree (3784 passed, 1 red test caused by slice A, to be repaired with one row) and is in review; slices B and D are being built; C, F, H, G11 and G12 wait. CI batch 6 follows the slice E commit. 0 live images today; no GPU use; FLUX requalification waits for the merged slices. Two PM decisions wait for the user's review: `edit_source_orientation: upright` on the committed self-hosted editor profiles, and the rotated CMYK JPEG on the Claude picture checks (refused today). Earlier today: batch 3 (queue merge c3ff3a0b, T55b.3 50c2c9ac, decisions 1232 to 1236) is green on CI at 2c4279f1 on its second run (run 53106442755; the first run 53092877222 was red on five tests, repaired in 2c4279f1). The cloud pull request 1 (T65 to T68) is merged locally with the two byte-pinned profiles kept at our bytes; its checks and batch 4 CI follow. T64: slices A and G are built, each failed its first review, was repaired, and is in delta review; slice E is being built. Three runtime edits of the PM in batch 3 had no independent review: `claude_runtime.py` (`NamedEditStageClient.complete` refuses two more arguments), `correction_jobs_api.py` and `job_queue.py` (no direct `sqlite3` import).

**Is the project on course? Partly.**
- The product direction is right: generation, edit and generate-then-correct exist in code with the planner, references, verification and delivery steps the user asked for; no rule violation of the worst class was found in source.
- It is behind on what the user decided in the last three days: the unlimited waiting queue (1205) is built and reviewed but not merged; eight decisions (section 3, group 5) have no code yet.
- The quality gate R-261 is unmeasured: no L40S run has happened, so "does it meet the target" cannot be answered today.
- The process is heavier than the user asked for (section 4, O-items) and is the main cause of slow delivery: one CI run takes about 55 minutes and each of the last three runs went red on inventory or fixture files, not on product behaviour.

## 2. Needs the user's decision

Nothing open. D1 to D9 were answered on 2026-12-31 (decision 1230):

| # | Answer | Follow-up task |
|---|---|---|
| D1 | The Antigravity worker stack stays ("có thể xài") | none; O2 closed |
| D2 | Inventories keyed by symbol name; line and digest witnesses go | T65, cloud branch |
| D3 | Short brief for small non-runtime tasks | T66 (template, footer, brief lint), cloud branch |
| D4 | Retire `wp8_*` once no gate evidence depends on it | T67, cloud branch: still in use, so the user keeps it ("cứ giữ nha", 2026-12-31) |
| D5 | Finish T55b.3 | review of commit b35cd3a2, then rebase and merge after the queue |
| D6 | Merged worktrees deleted (`mcmessy`, `oaiident`, `refedit1230`, `allow1230`); `unplanned1230` stays | done; T64 plan copied to `.tmp/pm-state/plans/T64-PLAN.md` |
| D7 | Rewrite references so the 501 remaining closed task files can move | T68, cloud branch |
| D8 | `with_references: enhance` is the default; the typed prompt is used when no enhanced prompt exists | none: `configs/dev.yaml:2410` already says so |
| D9 | Latency stays measured-only until the L40S run | none |

## 3. Work state

Verified on 2026-12-31 in git or code, not taken from documents. "Branch" = `r3-batch-20261011`. GitHub `main` is cd9e6bbd (batch 2, green).

### Group 1: done and integrated (code is in the branch)

| Item | What | Evidence |
|---|---|---|
| T-INT | Batch 1, promoted to main | f3a1f15f, main c5c7e9fa |
| T55g, T55h, T55c | Exact user references in OpenAI edit checks; typed COUNT bound to one ADD; OpenAI identity judge | 6e3e71ca, aec9667c, de63efa3 |
| T55b.1, T55b.2 | OpenAI COUNT for edit and generation | e2d54e3f, eb5644c4 |
| T56 | Evidence for one optional unplanned-edit check | 00cac32f, 81568719 |
| T22b | Multi-concept store, descriptions before the PIN step, vector fill fix | 66d1d0f5..c3a7bb24, c6304734, 46857dc9 |
| T22b import | Store import of 905 pictures, 6,586 records (data, user PIN 18:39) | `.tmp/tint1230/storeplan3/import.json` |
| T17 steps 1, 5 | Paged store reads; one chooser call for several keywords | 544128a7, 30ddf6b0 |
| T22c fixes | Restored-form scoring, Japanese names, occurrence mark | 8b06553c, 55d9d1fd, 8ec7fbd6, ad2fa40a |
| T6 (contract), T58, T62, T63 | Per-request generation mask; restore unchanged pixels; per-request switch; off by default for whole-picture edits with a UI note | 8900246a, 0f27e6a5, 95eac462, a64fb958 |
| T61 (7 of 15) | Lane parity repairs | 781b543a, 4ab89917 |
| T-INT2 | Batch 2 with its CI repairs; CI run 52976307586 green 21:54, main promoted | cd9e6bbd = GitHub `main` |

### Group 2: built, not integrated

| Item | Where | Waits for |
|---|---|---|
| T59 waiting queue, slices A and B (1205) | worktree `add1230`, head a25c72fc; third review PASS 19:30 | The 41 conflicts are resolved and tested (594 queue, mask and restore tests; 17,651 profile and inventory tests with 12 that passed only on rerun; lint and mypy clean): merge commit 560f5974 in worktree `placement1230`, parents dc56da88 and a25c72fc. Left: merge 560f5974 into the branch (the branch moved on by the witness refresh and the audit archive), rerun the registry tests, push, CI |
| T55b.3 blind extra COUNT reading | worktree `oaicount2`, commits b35cd3a2 + e866da5f (reviewed PASS) | Rebase onto the branch and merge after the queue (D5) |
| T65 inventories keyed by symbol name | branch `cloud/process-t65-t68`, commits 80e117f0, 137807ce | PM: CI and merge of the draft pull request |
| T66 short brief form | same branch, 7071c850, 2797dfce | same |
| T67 `wp8_*` scan (nothing removed) | same branch, 429d7f6e | same; the modules stay (user, 2026-12-31) |
| T68 497 closed records archived, references rewritten | same branch, fef3ea69, f9938cae, 62c0667c | same; the queue and T55b.3 branches edit some of the same lines |
| 10 of the 16 stale markers | same branch, 48045c51, 284ed078 | same |

### Group 3: in progress

| Item | State |
|---|---|
| Batch 3 (local, not pushed) | Queue 560f5974 merged as c3ff3a0b with no conflict (1,438 focused tests passed; 2 witness rows fixed by regenerating the manifest). T55b.3 squashed onto it as 50c2c9ac: 9 keep-both conflicts resolved by the PM, the stale `MAX_REPORT_BYTES` fixture row dropped, VLM role vocabulary 21, OpenAI `ROLE_CONTRACTS` 18 (763 focused tests passed). Uncommitted repairs after the pre-push lint: two flake8 findings, and `NamedEditStageClient.complete` (`claude_runtime.py`) now takes and refuses the two new base arguments (PM's own runtime change, fail-closed, NOT reviewed by a worker). `test_a_job_that_waits_too_long_expires` was red under machine load (submissions 0.3-0.45 s against a 0.3 s wait bound, measured by a probe; red on the queue tree too): bound raised to 3 s in the test. Left: last test run, commit, lint ALL CLEAN, push, CI. |
| Cloud pull request 1 (T65 to T68) | Built and reviewed in the cloud session (12 commits, no AI attribution in commits). CI run 53073147166: 8,596 passed, 2 failed (`test_demo_overlay_655.py`: T68 edited two byte-pinned profiles `configs/evaluation/r3-gen-8gb*.example.yaml`). The user confirmed the merge (1236) and that WP8 stays (1234). Left: merge after batch 3 is green, keep our bytes of the two profiles, batch 4 CI. |

### Group 4: not started

| Item | Note |
|---|---|
| T4g FLUX requalification, then T46 and T24c live checks | After batch 2 is green |
| T22c remainder | Chooser test of five candidates, three live pictures with the imported store |
| T43 count qualification | Needs T55b.3 |
| T47b grammar measurement | Needs the local model |
| T6 mask upload on the test page | No upload control in `test_ui/page.html` |
| Queue slice C and later | Not verified as built |
| Local `*.local.yaml` profiles | Need the batch 2 and queue keys in one edit before the next live start |
| L40S gate run, H200 run, run 439 | Wait for the user's go (rental, spend) |

### Group 5: decided or asked by the user, not done

| Decision | Missing | Evidence |
|---|---|---|
| 1205 | Unlimited waiting queue in the branch (see group 2); the branch still refuses with `max_queue_jobs` | `configs/dev.yaml:2049`, no `job_queue.py` |
| 1214, 1222 (T64) | Every VLM role on Claude and OpenAI: OpenAI registers 12 of 20 roles; Claude lacks 3 | `openai_vlm_settings.py:82-95`, `vlm_backends.py:415-434`; plan only in `allow1230/.tmp/t64plan/PLAN.md` |
| 1215, 1221 | Rotated photos are still refused by several verifiers and by the Claude audit | `visual_verifier.py:1275`, `audit_provider_clients.py:578-587` |
| 1216 | Editor turns a rotated source upright by a profile value | No such key; `openai_image_backend.py:515` |
| 1223 | References for OpenAI generation | `generation_pipeline_runtime.py:2654` raises `openai_image_references_unsupported` |
| 1210 | Remaining 8 of 15 lane parity repairs | T61 |
| 1201 (T17 steps 2-4) | Only steps 1 and 5 exist | no commit |
| 1199 (T60) | Mid-turn message delivery to a Codex console | no route in `tools/agent-workflow` |
| 1197 | Hard-prompt cases only partly fixed | T22c |
| 187 A (T31) | January credit rows in the round profiles | only the import profile has `2027-01` |
| 1217 | Cannot tell: downscaling exists on one OpenAI route, coverage of every cloud editor unverified | to check |

Markers: 10 of the 16 stale `applied: pending` markers are updated and their rows archived (2026-12-31). Six stay `pending`, because only local, untracked files can show them: 1209 (downscaled import pictures), 1213 (deletion of worker chats), 1219, 1220, 1226 and 1228 (credit, cloud consent and paid calls of the store import).

## 4. Open problems, heaviest first

State: open / fixing / done. P = pipeline off course, C = code against the rules, O = more complex than asked, R = rules and documents.

| Id | Where | Problem | Fix | State |
|---|---|---|---|---|
| P1 | both job services | Waiting jobs are refused beyond a count (against 1205) | Merge 560f5974 into the branch | fixing |
| P2 | `openai_vlm_settings.py`, `vlm_backends.py` | VLM roles missing on OpenAI (8) and Claude (3) (against 1214, 1222, "OpenAI usable on every lane like Haiku and local") | T64 slices A-H | open |
| P3 | verifiers, Claude audit, OpenAI editor | Rotated and oversize user photos refused (1215, 1216, 1221) | One task for all lanes | open |
| P4 | `generation_pipeline_runtime.py:2654` | OpenAI generation refuses references (1223) | Part of T64 | open |
| P5 | R-261 | No measurement on the gate hardware | L40S run after the features land | open |
| P6 | `correction_jobs_api.py:1479-1674`, `correction_api.py:414-438` | Human review routes and the older reviewed-corrections path stay beside the automatic flow (the end state is automatic, R-070) | Proposal only: isolate or retire after the gate | open |
| P7 | generation job with `input_image` and correction job | Two edit entry points with different plan-less rules | Proposal only: one entry | open |
| P8 | `docs/architecture.md:37,50-52`, `docs/generation-pipeline.md:45`, `IMPLEMENTATION_PLAN.md`, `REQUIREMENTS.md:3` | Documents behind the code: order of audit and retrieval, missing input image, mask, queue, OpenAI lanes; requirements refreshed only to decision 1007 | Refresh at batch 3 acceptance | open |
| C1 | `src/image_correction/claude_client.py:584` | Claude OCR ignores the profile's `claude.base_url` (section 5: a profile value must take effect) | Use the owner's value or refuse a non-null one | open |
| C2 | `src/image_correction/vast_host.py:2739-2742` | A failed `nvidia-smi` is silently replaced by the profile's VRAM number | Fall back only on dry run or explicit argument | open |
| C3 | `src/image_correction/config.py:6397` | `candidate_limit` has a source floor of 20 with no stated reason | `ge=1` or a documented invariant | open |
| C4 | `vast_host.py:298-302` | Source floor 0.5 on a host threshold | Accept (0, 1] or classify | open |
| C5 | `vast_host.py:1327`, `llama_build.py:299,308` | Hardcoded 60 s and 30 s timeouts | Take from the profile | open |
| C6 | `editor_process.py:445-446`, `sam3_process.py:167-168` | Missing environment variable falls back to a source default path (inside the root) | Require the variable | open |
| C7 | `qwen_service.py:1083`, `orchestration.py:290-305` | Hidden default argument; an unused one-worker queue class | Make required; delete | open |
| O1 | `tasks/` | 1,130 closed records moved to the archive by the audit, 497 more by T68; 4 of the 501 stay because a test or a current procedure uses them | T68, cloud branch | fixed on the cloud branch, not merged |
| O2 | `tools/agent-workflow/agy_*`, tests | Antigravity stack, about 38,000 lines, unused | Kept by the user (D1) | done |
| O3 | ratchet and registry files, about 55 test files | Line and digest witnesses fail on unrelated edits (three red CI runs in two days) | T65, cloud branch: rows keyed by symbol name | fixed on the cloud branch, not merged |
| O4 | brief template, footer, lint; about 63,000 characters of mandatory reading per agent | Heavier than "result first" | T66, cloud branch: short brief form; the amount of mandatory reading is unchanged | fixed on the cloud branch, not merged |
| O5 | `wp8_*`, 9 modules | Old evaluation package | T67: not removed, three committed profiles, a run kind and a runtime importer use it ([scan](R3_PROCESS_T65_T68_TASK.md)). The user keeps the package | closed |
| O6 | `config.py` 19,945 lines; 7 source files above 5,000 lines; tests 883,000 lines against 443,000 of source | Size | Split on touch only; no refactor round | open |
| O7 | qualification layer (6 modules), 8 ledger modules, 4 job modules | Parallel machinery | Proposal: one runner, one ledger core, after the gate | open |
| O8 | `.tmp/pm-scripts/` 1,182 one-off scripts | Temp not deleted | Delete all but the live few | open |
| R1 | `docs/agent-workflow.md`, `tools/agent-workflow/CODEX_JOBS.md`, `CLAUDE_CLI_SUBAGENTS.md`, `tasks/PROJECT_CONTEXT.md` | Describe an earlier worker setup (Codex only, print mode, five tiers) | Marked OUTDATED today; move to the archive with D7 | fixing |
| R2 | `docs/shared/AGENT_PEER_RULES.md:12` | Says at most 5 busy workers, the project rule is 4 (S14). The file is shared with another repository | Not a conflict in practice (4 is inside 5); align when both projects agree | open |
| R3 | `docs/README.md:11`, `README.md:31` | Release 0.14 and 0.15, the rule file says 0.34 | Refresh with P8 | open |
| R4 | `.agents/log.md`, `.agents/registry.json` | Dead state files still tracked and named by an Antigravity profile | Remove with D1 | open |
| R6 | `tools/agent-workflow/tests/test_standing_rules.py:218` | Red before the audit: the test wants "Haiku 5.5 high" in rule S22, the rule text no longer has it (tools tests are outside the CI shards) | Align the test with S22 | open |
| R5 | `tasks/DECISIONS_INDEX.md` | 6 of 16 stale `applied: pending` markers left (section 3) and about 500 older ones | 10 of the 16 updated on the cloud branch; the other six have no tracked evidence (the PM can add it from the laptop); the older ones wait | fixing |

Checked and clean in source: no stub or TODO in required paths, no write outside the project root, no keyword or per-language list deciding an outcome, no pasted reference pixels outside the two named exceptions, no inventory entry classed `defect`. Not covered by this audit: provider fallback logic end to end, the stop path of every subprocess, the `keep_unchanged` implementation, smoke and qualification modules, the Vast and H200 profiles, and decisions older than 1195.

## 5. Next three tasks

1. Batch 4: the cloud pull request 1 merge with the two-profile repair, one CI run, main promoted when green.
2. T64: integrate slices A and G when their delta reviews pass, slice E after its review; then slices B, C, D, F, H.
3. The FLUX requalification (T4g) and the live laptop rounds the user allowed (1235).

Dates and slips: `.tmp/pm-state/next-tasks.md`.

## 6. Log

- 2027-01-01 21:25. T64 slice A (OpenAI lane for `count_source`, `image_reader`, `merged_vlm`, decision 1214) merged on the branch after three repair rounds and a PASS review; integration run 3748 passed, 0 failed (with a 40-file importer run), combined-tree run 926 passed; offline evidence only, 0 live calls; six residuals in `implementation-notes.md`. The repair of the red batch 5 is committed (129 cases; two product regressions of slice G fixed); its review found one more P2 (a fitted automatic reference stays in memory when the call is refused before sending), in repair. T64 slice E passed review after three repair rounds and is being integrated. Nothing of this is pushed yet: one CI run (batch 6) follows for all of it.
- 2027-01-01 19:20. Batch 5 (T64 slice G, head 187b44bd) is RED on CI (run 53132488593: 7 of 8 shards, about 125 failing cases in 19 test files; main stays bddd1e2f, repository private). Not yet measured per case: stale test fixtures for the new required settings or a product regression in the Gemini and OpenAI Images editor routes. Cause on the process side: the slice's builders and reviewers ran only its direct tests and the PM pushed without a run of the importers of the changed modules. Repair `t64gfix` started 19:22; slice G counts as NOT accepted until a green run.
- 2027-01-01. Batch 4 (merge of the cloud process branch, bddd1e2f) green on CI 17:40 (run 53119869159), main = bddd1e2f. T64 slice G (editor source orientation 1216, scaled reference transfer 1217) merged after three review rounds (last verdict PASS) with its inventory rows; offline evidence only, 0 live images; the qualification evidence of the editor routes is stale and is renewed before a live run. Slices A and E: repaired, in delta review. Open for the owner: a rotated CMYK JPEG is refused on the Claude picture checks (no lossless upright form the provider accepts; slice E, not merged). Known red outside today's work: the workflow "Curator frontend checks" fails on every main push since 2026-12-16 (ESLint errors in a frontend test file); it is not part of the CPU contract tests gate and is not fixed.
- 2027-01-01. PM decision pending user review (T64 slice G, not merged yet): the committed self-hosted editor bindings and their listeners get `edit_source_orientation: upright` (decision 1216 allows it), because with `preserve_bytes` a masked edit of a photo that carries a rotation tag is refused. The other route would keep `preserve_bytes` and let only the project's own listener accept tagged sources. It stays a profile value; an untagged photo keeps its bytes.
- 2027-01-01. Batch 3 pushed 14:23 at 2c4279f1; first CI run red on five tests (two stale role-count asserts, two count-route fixtures of T55b.3 that its review missed, one direct `sqlite3` import from the queue merge), second run 53106442755 green 15:54. T64 slice A (OpenAI lane for `count_source`, `image_reader`, `merged_vlm`) and slice G (editor orientation 1216, scaled references 1217) built; first reviews FAIL (A: two P2, G: four P2), both repaired, delta reviews running. Cloud pull request 1 merged locally.
- 2027-01-01. CI run 53072921135 on abc11990 green 10:13; main promoted to abc11990, repository private 11:13. Queue and T55b.3 merged locally (batch 3, not pushed). Cloud pull request 1 exists, its CI red on two byte-pin tests. Decisions 1232 to 1236 (peer sessions by recent activity, WP8 stays, live rounds allowed inside the ledgers, local work only, cloud pull request merged by the PM). The old PM session archived, two stale peer sessions deleted with the user's go.
- 2026-12-31. T65 (80e117f0, 137807ce) done on the cloud branch: round 1 FAIL (stale entry counts let a registered table grow), round 2 PASS.
- 2026-12-31. T66 (7071c850, 2797dfce) done: round 1 FAIL (a second path in `Scope` was accepted), round 2 PASS.
- 2026-12-31. T67 (429d7f6e) done as a scan, no module removed: round 1 FAIL (two errors in the scan), round 2 PASS.
- 2026-12-31. T68 (fef3ea69, f9938cae, 62c0667c) done, 497 of 501 records moved: round 1 FAIL (three decision rows and nine cited lines), round 2 PASS.
- 2026-12-31. Markers (48045c51, 284ed078) done, 10 of 16: round 1 FAIL (four rows without tracked evidence), round 2 PASS.
- 2026-12-31. Decision 1231: T65 to T68 and the 16 stale markers go to ONE cloud session on branch `cloud/process-t65-t68` (cut from `r3-batch-20261011`), which reviews with in-app QA agents, commits as `duongve` with no AI attribution, pushes only its branch and opens a draft pull request; the local PM runs CI and merges. The user starts it; not started when this line was written.
- 2026-12-31. Audit commits pushed to the branch 22:46 (head 34669d9c), no CI run on them yet.
- 2026-12-31. T55b.3 repaired (e866da5f) and delta review PASS 22:17; not yet in the branch.
- 2026-12-31. Queue merge resolved as commit 560f5974 in worktree `placement1230` (22:10); not yet in the branch.
- 2026-12-31. Batch 2 green on CI at 21:54 after three runs; main promoted to cd9e6bbd.
- 2026-12-31. User answered D1-D9 (decision 1230); four merged worktrees deleted.
- 2026-12-31. First audit under decision 1229. Rule file: AGENTS.md is the one rule file, CLAUDE.md points to it; added "read rules and status first, update status after, only what was asked, ask before adding, archive is reference only, source priority". Archived 1,130 closed task records to `tasks/archive/closed-20261231/` and the old status file. Marked four worker documents OUTDATED. Fixed the Step 0 conflict in PM_WORKFLOW_RULES. Protected T55b.3 with a local commit. Memory: three notes corrected (FLUX wording, peer names, handoff pointer).
