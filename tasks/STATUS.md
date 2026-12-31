# Status and audit

One file for the project state and the audit findings (decision 1229). Update it in place after every task and every audit; never create a second report file. Rules: [AGENTS.md](../AGENTS.md). Decisions: [DECISIONS_INDEX.md](DECISIONS_INDEX.md). Requirements: [REQUIREMENTS.md](REQUIREMENTS.md). The status file before this audit: [archive](archive/STATUS_R3_2026-12-31-pre-audit.md) (reference only).

## 1. Updated and conclusion

**Updated 2026-12-31 21:30 ICT** (audit by the PM with five read-only agents; branch `r3-batch-20261011` at cd9e6bbd plus the audit commit).

**Is the project on course? Partly.**
- The product direction is right: generation, edit and generate-then-correct exist in code with the planner, references, verification and delivery steps the user asked for; no rule violation of the worst class was found in source.
- It is behind on what the user decided in the last three days: the unlimited waiting queue (1205) is built and reviewed but not merged; eight decisions (section 3, group 5) have no code yet.
- The quality gate R-261 is unmeasured: no L40S run has happened, so "does it meet the target" cannot be answered today.
- The process is heavier than the user asked for (section 4, O-items) and is the main cause of slow delivery: one CI run takes about 55 minutes and each of the last three runs went red on inventory or fixture files, not on product behaviour.

## 2. Needs the user's decision

| # | Question | PM proposal |
|---|---|---|
| D1 | Remove the Antigravity worker stack (about 38,000 lines of tools and tests, O2)? Row 1110 says "for now" no Antigravity. | Remove; git keeps it if it is ever wanted again. |
| D2 | Loosen the inventories that go red on unrelated edits (O3: line and digest witnesses of the literal and table ratchets)? | Keep one scan per rule keyed by symbol name, drop the line and digest witnesses. The rule "no hardcoded choice" stays checked. |
| D3 | Smaller brief and less mandatory reading for small, non-runtime tasks (O10, O11)? | Yes: goal, finish line, scope and footer only; the full template for large or runtime work. |
| D4 | `wp8_*` evaluation package (about 30,000 lines with tests, O6) has no current requirement. Retire it? | First confirm no gate evidence depends on it, then retire. |
| D5 | T55b.3 (blind extra COUNT reading for generated pictures) was never reviewed or merged; it sits as commit b35cd3a2 in worktree `oaicount2`, on an old base. Finish it or drop it? | Finish: review, rebase, merge after the queue. T43 needs it. |
| D6 | Five worktrees whose commits are all in the branch under other hashes (`mcmessy`, `oaiident`, `refedit1230`, `allow1230`, `unplanned1230`): delete? `allow1230` holds the T64 plan, `unplanned1230` holds the store import source (905 pictures). | Delete `mcmessy`, `oaiident`, `refedit1230` now; copy the T64 plan out, then delete `allow1230`; keep `unplanned1230` until the user says the import source is no longer needed. |
| D7 | 501 closed task files stay in `tasks/` because a test, tool or document still names them. Rewrite those references so they can move too? | Yes, as one small task; no behaviour changes. |
| D8 | `configs/dev.yaml:2410` has `with_references: enhance` while decision 1102 says today's value sends the typed prompt. Inactive while enhancement is off. Which one holds? | Follow 1102: change the committed value. |
| D9 | Latency (R-261: 30/30/40 s, 60 s per step) is checked only in the judging report; run-time stage deadlines are far larger (1,800 s on H200). Intended? | Keep as measured-only until the L40S run, then decide. |

## 3. Work state

Verified on 2026-12-31 in git or code, not taken from documents. "Branch" = `r3-batch-20261011`. GitHub `main` is still c5c7e9fa (batch 1).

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
| T-INT2 code | Batch 2 with its CI repairs | dc56da88, cd9e6bbd |

### Group 2: built, not integrated

| Item | Where | Waits for |
|---|---|---|
| T59 waiting queue, slices A and B (1205) | worktree `add1230`, head a25c72fc; third review PASS 19:30 | Merge into the branch: 41 conflicted files, merge in progress in worktree `placement1230` (Codex console `intq2`); then tests, push, CI |
| T55b.3 blind extra COUNT reading | worktree `oaicount2`, commit b35cd3a2 (unreviewed) | D5 |

### Group 3: in progress

| Item | State |
|---|---|
| Batch 2 green on CI | Run 1 red (139 tests: role tables and fixtures), run 2 red (1 test: source witness), run 3 (52976307586) started 20:50. Green = promote main. |
| This audit | Sections 2 and 4 wait for the user. |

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

Stale `applied: pending` markers (the decision is in fact applied; the marker needs updating): 1195, 1196, 1198, 1200, 1202, 1204, 1206, 1209, 1211, 1212, 1213, 1219, 1220, 1225, 1226, 1228.

## 4. Open problems, heaviest first

State: open / fixing / done. P = pipeline off course, C = code against the rules, O = more complex than asked, R = rules and documents.

| Id | Where | Problem | Fix | State |
|---|---|---|---|---|
| P1 | both job services | Waiting jobs are refused beyond a count (against 1205) | Merge T59 | fixing |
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
| O1 | `tasks/` | 1,130 closed records moved to the archive today; 501 stay because something names them | D7 | fixing |
| O2 | `tools/agent-workflow/agy_*`, tests | Antigravity stack, about 38,000 lines, unused | D1 | open |
| O3 | ratchet and registry files, about 55 test files | Line and digest witnesses fail on unrelated edits (three red CI runs in two days) | D2 | open |
| O4 | brief template, footer, lint; about 63,000 characters of mandatory reading per agent | Heavier than "result first" | D3 | open |
| O5 | `wp8_*`, 9 modules | Old evaluation package | D4 | open |
| O6 | `config.py` 19,945 lines; 7 source files above 5,000 lines; tests 883,000 lines against 443,000 of source | Size | Split on touch only; no refactor round | open |
| O7 | qualification layer (6 modules), 8 ledger modules, 4 job modules | Parallel machinery | Proposal: one runner, one ledger core, after the gate | open |
| O8 | `.tmp/pm-scripts/` 1,182 one-off scripts | Temp not deleted | Delete all but the live few | open |
| R1 | `docs/agent-workflow.md`, `tools/agent-workflow/CODEX_JOBS.md`, `CLAUDE_CLI_SUBAGENTS.md`, `tasks/PROJECT_CONTEXT.md` | Describe an earlier worker setup (Codex only, print mode, five tiers) | Marked OUTDATED today; move to the archive with D7 | fixing |
| R2 | `docs/shared/AGENT_PEER_RULES.md:12` | Says at most 5 busy workers, the project rule is 4 (S14). The file is shared with another repository | Not a conflict in practice (4 is inside 5); align when both projects agree | open |
| R3 | `docs/README.md:11`, `README.md:31` | Release 0.14 and 0.15, the rule file says 0.34 | Refresh with P8 | open |
| R4 | `.agents/log.md`, `.agents/registry.json` | Dead state files still tracked and named by an Antigravity profile | Remove with D1 | open |
| R6 | `tools/agent-workflow/tests/test_standing_rules.py:218` | Red before the audit: the test wants "Haiku 5.5 high" in rule S22, the rule text no longer has it (tools tests are outside the CI shards) | Align the test with S22 | open |
| R5 | `tasks/DECISIONS_INDEX.md` | 16 stale `applied: pending` markers (section 3) and about 500 older ones | Update the 16 with the next decision edit | open |

Checked and clean in source: no stub or TODO in required paths, no write outside the project root, no keyword or per-language list deciding an outcome, no pasted reference pixels outside the two named exceptions, no inventory entry classed `defect`. Not covered by this audit: provider fallback logic end to end, the stop path of every subprocess, the `keep_unchanged` implementation, smoke and qualification modules, the Vast and H200 profiles, and decisions older than 1195.

## 5. Next three tasks

1. Get batch 2 green on CI and promote main (run 52976307586; if red, fix the named test, one more run).
2. Finish the queue merge (41 conflicts in `placement1230`), run the registry and role-table tests before the push, then batch 3 CI.
3. T64 with the rotated-photo and OpenAI-reference work (P2, P3, P4), after the user answers D1 to D3 so the work runs on the lighter process.

## 6. Log

- 2026-12-31. First audit under decision 1229. Rule file: AGENTS.md is the one rule file, CLAUDE.md points to it; added "read rules and status first, update status after, only what was asked, ask before adding, archive is reference only, source priority". Archived 1,130 closed task records to `tasks/archive/closed-20261231/` and the old status file. Marked four worker documents OUTDATED. Fixed the Step 0 conflict in PM_WORKFLOW_RULES. Protected T55b.3 with a local commit. Memory: three notes corrected (FLUX wording, peer names, handoff pointer).
