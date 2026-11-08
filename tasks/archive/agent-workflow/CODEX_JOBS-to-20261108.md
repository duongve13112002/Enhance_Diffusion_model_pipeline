# Archived verbatim: tools/agent-workflow/CODEX_JOBS.md before 2026-11-08

Superseded by decision 596 (Codex as `cli_worker.py --backend codex` workers). Live page: [CODEX_JOBS.md](../../../tools/agent-workflow/CODEX_JOBS.md).

---

# Codex jobs (PM-launched)

Policy limits come from [PM_POLICY](../../tasks/PM_POLICY.md); this page adds nothing beyond what the repository states.
**Machine-local:** Codex runs through the user's machine-level Codex plugin in Claude Code. Its commands, flags and install are not part of the repository.

## Launch

- Models and tiers: Luna (tier 1), Sol 6.1 (tier 2 first choice), Astra (tier 4, at most 3 attempts). Attempt budgets and who goes first: the Codex ladder text is archived verbatim in [PM_POLICY-to-20261012](../../tasks/archive/PM_POLICY-to-20261012.md) (Codex ended, decision 209).
- Briefs end with the [footer](../../tasks/AGENT_BRIEF_FOOTER.md). Codex sandboxes cannot write the test-slot lock directory, so Codex agents run tests directly, singly, with `-n` at most 2 (footer rule 10). The Codex sandbox denies `.secrets/`.
- The launch command and arguments: not documented in the repo. The PM uses the machine-local plugin (skills `codex:rescue`, `codex:setup`).
- Register the job in `.tmp/pm-state/agents.json` as `{kind: "codex", id, cwd, label, started, max_minutes}` (format in the header of [pm-supervisor.ps1](pm-supervisor.ps1)).

## Watch

- `pm-supervisor.ps1` reads the registry and reports events. It finds the plugin's `codex-companion.mjs` via `-Companion`, `$env:CODEX_COMPANION`, or the newest version in the user's Claude plugin cache (read-only lookup); without it Codex jobs report `status_unavailable`.
- Quota: check `rate_limits` in the newest rollout before large batches; on a limit substitute per decision 136; when a reviewer is out of quota, decision 243 applies (PM_POLICY "Quota").
- Concurrency: see PM_POLICY (Concurrency).

## Cancel

- Codex `cancel` and `status` run in the foreground with a short timeout, never as unbounded background commands (PM_POLICY self-check 3). Exact syntax: not documented in the repo.
- On every wake, list background shells and orphan agent processes and stop what has no owner. Stop processes only by recorded PID, never by name (footer rule 12).

## Review routing

Fresh reviewers are never weaker than the implementer; a stronger model reviews Luna's work. Astra and Fable review only as the archived [PM_POLICY-to-20261012](../../tasks/archive/PM_POLICY-to-20261012.md) allowed. Claude-scarce mode: PM_POLICY.
