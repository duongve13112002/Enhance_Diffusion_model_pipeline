# R3-CONCEPT-RETRIEVAL handoff after step 23 (archived verbatim, 2026-10-16)

Replaced by the handoff after item 25 in `tasks/R3_CONCEPT_RETRIEVAL_TASK.md`.

## Handoff

Dated 2026-10-16, after step 23 and the P2 fix. Under workflow D, the next batch runs in a fresh session.

- **Current status:**
  - Worktree `.tmp/worktrees/r3-concept-retrieval` on `e9f9fb95`, uncommitted. No Git writes.
  - On the corrected metric the stop rule is hit: accept-eligible fit r@5 is 0.877 (< 0.90) and the messy drop is 27.5 points (> 10).
  - `## Step 0 (next batch)` above waits for the PM.
  - Nothing is running. The board was at 0 MiB at the r23 teardown.
- **What was already done:**
  - Steps 1-23 (see Steps), most recently:
    - `phrase_v1` cue scopes; rule 6 (unaccented cue spans are flagged and only add candidates);
    - a fail-closed `WindowEvidence.negation_check`;
    - the pinned `Qwen3-Reranker-0.6B` backend with its manifest, and `rerank-pool`;
    - GPU runs `r22`/`r23`;
    - the `generic_single` cause and the abstention costs;
    - the restorer scout;
    - the P2 empty-pool fix with its test, and the restated figures.
  - Approved profile values, pending user review: `flagged_pool_size: 10`, and `allow_cloud: false` in the runtime local profile.
  - The reranker manifest is in the worktree at `configs/artifacts/qwen3-reranker-0.6b-e61197ed45024b0ed8a2d74b80b4d909f1255473.json` (untracked). The root copy is also untracked; the PM cleans it up.
- **What the next agent must do:**
  1. Read CLAUDE.md, the brief, Steps 21-23, `## Step 0 (next batch)` and the PM's answer to it; then follow its order.
  2. Keep these out of this task, as separate tasks:
     - the runtime profile no longer loads with the current code (the local-profile helper takes it, decision 386(3));
     - the keyword-gate skeleton defect;
     - vector packing;
     - the 4B reranker (only if fit is still < 0.90 after (a)-(d), with a PM go).
  3. Docs at acceptance only: `docs/knowledge-platform.md`, `docs/retrieval.md` and the prompts README registry row. Include the step-20 keys (`--negation-scope`, `--lexical-input`, `--acceptance-profile`, `fit-floors`, `self_retrieval_max_rank`) and the new ones (`--unaccented-cue-spans`, `negation_check`, `rerank-pool` and its `rerank_eval` keys).
  4. Reviews: one Sonnet review at the end; the high-risk second reviewer per the PM.
  5. Environment notes:
     - Gemma embeds need `.venv-embedding-gemma2`; plain `.venv` refuses them.
     - The shell guard refuses inline Python over 200 characters, computed command names and relative `Remove-Item`. Use scripts under `.tmp/r3-concept-retrieval/` and absolute paths.
     - Scripts that import worktree code run with `PYTHONPATH='src;.'`.
     - mypy for `scripts/` needs `MYPYPATH=src --explicit-package-bases`.
- **What must not be repeated:**
  - the GPU runs `r22`/`r23` (restated from their rows, `corrected.py`);
  - the `h21`/`h23` window runs and the cached embeds (the 757 flagged texts included);
  - the scout and the `generic_single`, abstention and whole-check analyses;
  - the profile revert;
  - mutant rounds 1-9;
  - the step-20 items (handoff archived verbatim in `tasks/archive/R3_CONCEPT_RETRIEVAL-handoff-step20-to-20261016.md`);
  - paid calls (none approved).
- **`not_run`:**
  - the confirm side;
  - the decision stage and the N059 fit;
  - the sealed set (PM only);
  - the restorer download (approved; next batch);
  - the 4B reranker;
  - Windows/Ubuntu CI (no push) and the full suite (worktree rule);
  - the Sonnet review.
- **Pre-existing failures (not this task):** 6 `test_claude_count_route.py` and 1 `test_sam_count_route.py` script tests; `test_vlm_diagnostic_config.py` on `r3-e2e-collector.example.yaml`.
- **Scratch kept:** the small scripts and `*.out` files in `.tmp/r3-concept-retrieval/` (cited above). The mutant copies were removed.
