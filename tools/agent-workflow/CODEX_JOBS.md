> OUTDATED (audit 2026-12-31, decision 1229): describes an earlier worker setup and is NOT in force; kept in place only because tests, tools or documents still read this path. Rules in force: AGENTS.md, tasks/PM_POLICY.md, .agents/ORCHESTRATION.md.

# Codex jobs

The current workflow uses native Codex subagents for all roles (1022, 1026). [PM_POLICY](../../tasks/PM_POLICY.md) owns model IDs, effort and review independence. Follow [orchestration](../../.agents/ORCHESTRATION.md) for reuse, slot limits and cleanup.

- Select model and effort explicitly. For a new context give the full scope, approved decisions, worktree, task file, checks, prior progress and [footer](../../tasks/AGENT_BRIEF_FOOTER.md).
- Use the project venv and root `test_slot.py` for tests. Follow the same worktree, secret and Git restrictions as the PM brief.
- Verify process identity before stopping owned processes. Report quota or availability blocks to the PM.

The project also supports [CLI workers](README.md#codex-workers) and [cross-agent coordination](../../tasks/archive/ORCHESTRATION-before-1022.md). Historical [plugin workflow](../../tasks/archive/agent-workflow/CODEX_JOBS-to-20261108.md).
