# Operational actions ledger (R3, decisions 770-1006)

Purpose: the decision rows below record actions whose evidence lives only in ignored local state (`.tmp/`, `.claude/`, agent memory, `.local.` profiles, deleted files) or that needed no change. `tasks/DECISIONS_INDEX.md` rows cite this note as their repository `applied:` file (aud1006a F1, fix1007a). Each entry holds the original marker text verbatim; the paths named there are not repository files and are not expected to exist in a fresh checkout.

Usage: read the entry of a decision id to see what was done and where the local evidence was. Verification status: taken verbatim from the pre-fix1007a index markers; not re-verified (the local files are ignored and may be gone).

| Decision | Original marker text (verbatim) |
|---|---|
| 770 | applied: .tmp/pm-state/agy.local.json |
| 775 | applied: .tmp/pm-state/pm-continuation.md |
| 776 | applied: .tmp/pm-state/pm-continuation.md |
| 777 | applied: .tmp/pm-state/agy.local.json |
| 778 | applied: .tmp/pm-state/pm-continuation.md |
| 780 | applied: .tmp/pm-state/pm-continuation.md |
| 782 | applied: .tmp/pm-state/pm-continuation.md |
| 783 | applied: .tmp/pm-state/pm-continuation.md |
| 785 | applied: data/r3-e2e-edit/sources/, data/r3-e2e-edit/source-approval-794.json |
| 793 | applied: .tmp/pm-state/pm-continuation.md |
| 794 | applied: data/r3-e2e-edit/source-approval-794.json |
| 801 | applied: configs/evaluation/lr779-verdict-gate.local.yaml |
| 803 | applied: configs/evaluation/lr779-verdict-gate.local.yaml |
| 806 | applied: .tmp/pm-state/pm-continuation.md |
| 807 | applied: .tmp/pm-state/database-import-807.json |
| 815 | applied: `.tmp/pm-state/cli-workers.json` (backup `cli-workers.20261130T180459.pre-q94.json`) |
| 817 | applied: 26.37 GiB deleted by `.tmp/pm-scripts/delete_q96.py` (link scan clean), D free 128.62 -> 155.01 GiB |
| 821 | applied: `audit/new_task.md`, `.tmp/pm-state/next-tasks.md` |
| 824 | applied: no profile change needed (medium already committed); board `r-20261031-planner-effort-ab` |
| 826 | applied: Q121/Q122 done 2026-12-03 17:5x; 21 worktree folders deleted after the user's admin robocopy, `git worktree prune` 2026-12-03 |
| 827 | applied: test_slot.json 2026-12-03; briefs from 2026-12-03 19:3x; Q125 no change |
| 828 | applied: user deleted the folder 2026-12-03 22:4x; A3x4 PASS on rerun |
| 836 | applied: .tmp/pm-scripts/dispatch_check.py --max-busy 4 |
| 838 | applied: .tmp/pm-scripts/agy_add_build.py |
| 850 | applied: tools/agent-workflow/gemini_prompt_header.txt, tests/support/lmf_plan_evidence.py (deleted) |
| 852 | applied: .tmp/pm-scripts/lr779-edit/lr779-edit-kit.json (unchanged) |
| 859 | applied: .tmp/pm-scripts/build_briefs.ps1, .tmp/pm-state/process-notes-20261205.md |
| 862 | applied: configs/evaluation/*-l3*.local.yaml (local, ignored) |
| 874 | applied: .tmp/pm-state/cli-workers.json |
| 884 | applied: no change needed (refusals already in HEAD; audit row AUD-020 = accepted-limit) |
| 892 | applied: no change needed |
| 904 | applied: memory claude-code-mode-findings-1208 (learn-only, no tracked change) |
| 905 | applied: memory claude-code-mode-findings-1208 |
| 921 | applied: .tmp/pm-state/cli-workers.json (backup cli-workers.before-q186.json), scratch deleted; launcher smoke passed (19d1f00d) |
| 940 | applied: runs/count-verifier/cntset-20261210/report-claude-haiku-blind-v12.json |
| 944 | applied: .tmp/agyimg1/RESULT.md |
| 946 | applied: runs/claude-provider/c11-haiku-laptop-4-route-a.sqlite3 (closed record) |
| 955 | applied: configs/evaluation/r3-test-ui-haiku-gen-l5e.local.yaml, configs/evaluation/r3-test-ui-haiku-edit-l3-ea798.local.yaml (local, ignored) |
| 957 | applied: memory agy-workers-claude-pm-only-1213 |
| 960 | applied: memory agy-workers-claude-pm-only-1213 |
| 961 | applied: .tmp/pm-state/task-tracker.md |
| 964 | applied: .tmp/pm-state/HANDOFF-20261213-AGY-PM.md |
| 965 | applied: .tmp/pm-state/HANDOFF-20261213-AGY-PM.md |
| 966 | applied: .tmp/pm-state/task-tracker.md |
| 968 | applied: .tmp/pm-state/task-tracker.md |
| 969 | applied: .tmp/pm-state/task-tracker.md |
| 970 | applied: configs/evaluation/r3-test-ui-haiku-edit-l3-ea798.local.yaml |
| 974 | applied: configs/evaluation/r3-test-ui-haiku-gen-l8-974.local.yaml |
| 975 | applied: .tmp/pm-state/task-tracker.md |
| 977 | applied: configs/evaluation/r3-test-ui-haiku-gen-l8-974.local.yaml |
| 978 | applied: .tmp/pm-state/task-tracker.md |
| 983 | applied: .tmp/pm-state/briefs/n5t2fin.head.md, n5t1rev.head.md, n5t3rev.head.md |
| 987 | applied: configs/evaluation/lr779-claude-named-edit-jobs-979.local.json (local) |
| 989 | applied: configs/evaluation/lr779-claude-named-edit-jobs-979.local.json (local) |
| 991 | applied: configs/evaluation/r3-test-ui-haiku-edit-l3-ea798.local.yaml (local) configs/evaluation/lr779-claude-named-edit-jobs-979.local.json (local) |
| 993 | applied: no change (profiles keep 512; already a profile value) |
| 995 | applied: configs/evaluation/lr779-claude-named-edit-jobs-979.local.json + ea798 manifest sha256 (local) |
| 996 | applied: .tmp/pm-state/task-tracker.md (row 4 FLUX ghost -> accepted limit) |
| 997 | applied: configs/evaluation/lr779-claude-named-edit-jobs-979.local.json + ea798 manifest sha256 (local) |
| 998 | applied: runs/lmf691-sonnet3/20261217T091325Z/lmf1-report.json; .tmp/worktrees/ROOT/.tmp/n7rca6/RESULT.md |
| 1000 | applied: runs/lmf691-haiku-r1000/20261217T134251Z/lmf1-report.json; runs/lmf691-sonnet-r1000/20261217T140254Z/lmf1-report.json |
| 1005 | applied: `configs/evaluation/r3-test-ui-haiku-edit-l3-ea798.local.yaml` (`max_calls_per_job: 5`, job manifest pin), `configs/evaluation/lr779-gemini-edit-verifier-jobs-976.local.json` (`calls_per_job: 5`) |
