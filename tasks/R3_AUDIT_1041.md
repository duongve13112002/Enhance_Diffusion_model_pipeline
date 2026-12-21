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
| Evidence retrieval | Supervised host runner and separate remote teardown | Source trace | The planned three completed cohorts alone require at least 369 JSON files. See [evidence volume](R3_L40S_READINESS.md#evidence-volume). | Open |

## Configuration audit

| Value | Key | Validation | Profile | Tests | Class |
|---|---|---|---|---|---|
| None introduced by this audit | None | No runtime choice or deployment change | Existing tracked profiles | Source and document checks only. Implementation tests belong to each repair. | No retained runtime literal |

## Handoff

- **Current status** Product review underway. No rental readiness claim.
- **What was already done** PM reconciled 36 historical status rows, checked selected workflow records and traced the host transfer boundary.
- **What the next agent must do** Reconcile confirmed product findings with current decisions and review subsequent integration deltas.
- **What must not be repeated** Historical paid windows, case-specific laptop changes or prior rejected cleanup.
