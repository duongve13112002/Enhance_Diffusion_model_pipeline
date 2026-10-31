# Decisions Index: applied rows archived 2026-10-31

Rows moved verbatim from [../DECISIONS_INDEX.md](../DECISIONS_INDEX.md) after their implementation was merged and pushed and CI 41134484537 passed (root `7b51b0ab`). Closing evidence: 538 T-COUNT-REFS `5b7b3c0a`; 540 and 543 T-PLANNER-EFFORT `6d9f941c` (A/B run `runs/planner-effort-ab/results.json`, verdict keep_medium); CI regressions fixed by T-CI-FIX-1031.

| Id | Date | Rule (one line) | Where it lives now |
|---|---|---|---|
| 538 | 2026-10-30 | User "1. Tui nghĩ cứ để chứ nhỉ ..." (option A): an unreadable count, any language, still gets references; only zero or negation blocks; no numeral list; exclusions record their reason. [full](DECISIONS_INDEX-condensed-rows-20261030.md) | applied: pending | T-COUNT-REFS (FLUX scope: requal after merge) |
| 540 | 2026-10-30 | User "Ok tui cho option A nha" (`q-20261030-planner-thinking`): output cap 16384 in every committed profile; per-role effort/thinking + thinking summaries in evidence; A/B 10 prompts x {medium, low}, at most 20 Haiku calls, own window, list shown first; low only if quality holds. [full](DECISIONS_INDEX-condensed-rows-20261030.md) | applied: pending | T-PLANNER-EFFORT |
| 543 | 2026-10-30 | User "1. Ok nha" (`q-20261030-439-output-cap`, recommended A): overlay `claude-haiku-primary-arm` to 16384, re-pinned; 439 window and evidence unchanged. | applied: pending | T-PLANNER-EFFORT |
