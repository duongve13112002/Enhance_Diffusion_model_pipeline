# Lessons Learned: entry archived 2026-10-12 (verbatim)

From the Tests and mutation evidence digest line on merges into the R3 batch branch (R3-DOCS-LEAN3 attempt 1 wording). The prevention text stays live in [LESSONS_LEARNED.md](../LESSONS_LEARNED.md).

Symptom (R3-FIX-282 A and B merges): tests no reviewer had run failed (JSON depth inventory for new parse sites, golden profile digests, model-gated Qwen preflight tests with drifted doubles); cause: reviewers ran only focused tests, and model-gated tests are skipped in CI and worktrees (no models).
