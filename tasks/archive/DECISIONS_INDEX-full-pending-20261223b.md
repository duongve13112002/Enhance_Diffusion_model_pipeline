# Decisions Index: full text of condensed pending rows 2026-12-23

Verbatim copies of rows of [DECISIONS_INDEX.md](../DECISIONS_INDEX.md) whose rule cell was condensed (decisions 165, 263). Not read by `decision_rows.py`; searchable with `recall.py`.

| Id | Date | Rule (one line) | Where it lives now |
|---|---|---|---|
| 1006 | 2026-12-18 | User "Ok bạn làm giùm tui nha" (on the peer report that the Co-Authored-By reminder overrode the no-attribution rule): set `"attribution": false` in the local Claude Code settings. Same message: once all work is done, one task reviews the whole project for (1) rule violations by the PM/agents, (2) hardcoded or rule-based logic, (3) drift from the project goal. Status: `.claude/settings.local.json` (backup `.tmp/pm-state/backup-settings.local.json-20261218`); audit task: pending. | applied: pending | 589, 344 |
| 1002 | 2026-12-18 | User "Ok A nha": after decision 1001 reruns (0/3 intent_met; vn-02 r23 and attr-02 r15 near-miss with old content left at the edited object's edges), one read-only Sonnet RCA worker (edgerca) finds the root cause of the edge remnant (mask extent, FLUX thin-edge handling, compositing or other) from the run records; no Haiku call, no GPU; the PM reports to the user before any fix. vn-04 `binding_version` seen once: recorded only (996). | applied: pending | 1001, 996, 983 |
