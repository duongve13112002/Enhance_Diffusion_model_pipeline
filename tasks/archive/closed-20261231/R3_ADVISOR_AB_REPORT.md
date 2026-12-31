> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Advisor A/B pilot (decision 266)

Same brief (`R3-H200-PROFILE` CPU part, attempt 1), same base `e5417055`, Claude Sonnet 5.5 effort high, one turn each. Arm A ran with `--advisor opus`; arm B without. Numbers come from each run's final `result` event (`modelUsage`) and the stream-log timestamps. One pair only: a direction, not a measurement.

| Measure | Arm A (advisor Opus 5.5) | Arm B (no advisor) |
|---|---|---|
| Cost (USD) | 3.14 = Sonnet 2.83 + Opus 0.31 | 3.36 (Sonnet only) |
| Sonnet output tokens | 73,187 | 96,243 |
| Sonnet cache read / write tokens | 8.11 M / 0.31 M | 10.52 M / 0.33 M |
| Advisor tokens | 50,267 in (uncached), 5,481 out | none |
| Wall time (stream log first to last write) | about 20 min | about 35 min |
| Delivered | `total_reference_limit` 4 -> 10; 30 tests; R-134 partial (no H200 Qwen edit route: runtime and snapshot pin need a decision); R-169 blocked | H200 Qwen-Image-2.1 and Klein 4B routes (evaluation-only, unqualified, all-zero digests, not in the correction order); reference limits 10; Klein 9B behind the licence acknowledgement; a new endpoint-identity check in `EditorSettings`; 30 tests; note N081 |
| Mutants | 8 of 8 killed | 9 of 9 killed |
| Review findings | not reviewed (diff discarded) | see the review file once it lands |

## Reading

- Cost per arm differs by 7 %; the advisor's uncached input makes each consultation expensive (about 0.24 USD at 58K context in the probe).
- Arm A stopped earlier and narrower: it declined to add the H200 Qwen route without a runtime decision, which is the more conservative reading of CLAUDE.md section 2; arm B added unqualified evaluation-only routes. Which reading is right is a review question, not a cost one.
- PM proposal (pending user review): keep the advisor off by default; reconsider it for high-risk design tasks where a narrower, more conservative result is worth the time saved, with a second paired run before any rule change.

## Disposition

Arm B diff (`r3-h200-base-20261011`, `333707d8`) goes to review and, if accepted, to the batch. Arm A diff is discarded; its task file stays in its worktree until the worktree purge.
