> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Git continuation for R3-A2-DV2 (sandbox-blocked)

Only a PM in an environment permitted to write the canonical Git metadata may run these commands. They were not run here. Review the complete incoming staged diff and current task files first. Keep the branch `r3-a2-digest-v2-20261007`, configured user author/committer, and no attribution trailers. No push.

The working tree contains the final candidate; the index still has three unmerged entries and the incoming E2 changes. The two recovery patches were checked and applied/check-applied successfully in an owned isolated scratch tree before its deletion. This sequence preserves the requested merge-first boundary without losing DV2. Existing new task/report/test files remain untracked until the second commit.

```powershell
git status --short
git config user.name
git config user.email
# Restore only the DV2 tracked code/fixture deltas to the staged merge baseline.
git restore --worktree -- src/image_correction/embedding_families.py src/image_correction/embedding_server.py src/image_correction/knowledge_auto_bundles.py src/image_correction/knowledge_index.py src/image_correction/openai_embeddings.py tests/unit/test_knowledge_auto_bundles.py tests/unit/test_knowledge_auto_bundle_service.py
# Conflict baseline is the accepted A2 parent; the new profile baseline is E2.
git restore --source=HEAD --worktree -- src/image_correction/config.py src/image_correction/knowledge_production.py docs/note/README.md
git restore --source=MERGE_HEAD --worktree -- configs/services/embedding-gemma2.example.yaml
git apply tasks/reports/R3_A2_DIGEST_V2_MERGE_RESOLUTION.patch
git add src/image_correction/config.py src/image_correction/knowledge_production.py docs/note/README.md configs/services/embedding-gemma2.example.yaml
git diff --cached --check
git diff --cached --stat
git commit -m 'Merge embedding family support with automatic reference bundles'
# The new test file already contains the final bytes; exclude its creation hunk.
git apply --exclude=tests/unit/test_knowledge_digest_v2.py tasks/reports/R3_A2_DIGEST_V2_IMPLEMENTATION.patch
git add src/image_correction/embedding_families.py src/image_correction/embedding_server.py src/image_correction/knowledge_auto_bundles.py src/image_correction/knowledge_index.py src/image_correction/knowledge_production.py src/image_correction/openai_embeddings.py tests/unit/test_knowledge_auto_bundles.py tests/unit/test_knowledge_auto_bundle_service.py tests/unit/test_knowledge_digest_v2.py tasks/R3_A2_DIGEST_V2_TASK.md tasks/R3_A2_DIGEST_V2_PREMORTEM.md tasks/STATUS.md tasks/PROJECT_CONTEXT.md tasks/IMPLEMENTATION_PLAN.md tasks/reports/R3_A2_DIGEST_V2_CHECKS.txt tasks/reports/R3_A2_DIGEST_V2_MUTANTS.json tasks/reports/R3_A2_DIGEST_V2_MYPY_FIXTURES.txt tasks/reports/R3_A2_DIGEST_V2_SOURCE_HASHES.json tasks/reports/R3_A2_DIGEST_V2_MERGE_RESOLUTION.patch tasks/reports/R3_A2_DIGEST_V2_IMPLEMENTATION.patch tasks/reports/R3_A2_DIGEST_V2_GIT_RESUME.md tasks/reports/R3_A2_DIGEST_V2_CLEANUP.json
git diff --cached --check
git diff --cached --stat
git commit -m 'Bind automatic threshold digest v2 to embedding run identity'
git status --short
```

Before each commit, inspect the intended diff and hooks for unwanted attribution. Stop if the current bytes differ from the saved source hashes or the branch/parents differ. The PM records real commit IDs and outcomes; the task never claims them in advance. Independent DV2/E2 review, inherited fixture typing debt, scope requalification and acceptance remain separate gates.
