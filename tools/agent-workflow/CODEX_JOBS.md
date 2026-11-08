# Codex jobs

Codex runs as project CLI workers (decision 596): `cli_worker.py start --backend codex --profile <role> --codex-config <local copy>`, then `send`, `status`, `retire --purge-transcript` like Claude workers. Roles, tools, write areas, hooks and the local config copy: [README "Codex workers"](README.md#codex-workers). Rights equal Claude workers inside the worktree (decision 612).

- Policy limits (slots, routing, quota): [PM_POLICY](../../tasks/PM_POLICY.md); orchestration: `.agents/ORCHESTRATION.md`.
- Briefs end with the [footer](../../tasks/AGENT_BRIEF_FOOTER.md); tests run through `test_slot.py` (the local copy's `runtime.extra_write_paths` grants `.tmp/pm-state/test-slots`; tracked value `[]`).
- Quota: check `rate_limits` in the newest rollout before large batches; on a limit follow PM_POLICY "Quota".
- Stop processes only by recorded PID, never by name (footer rule 12).

The former plugin-launched page (Luna/Sol/Astra tiers, `agents.json` registry) is archived verbatim: [CODEX_JOBS-to-20261108](../../tasks/archive/agent-workflow/CODEX_JOBS-to-20261108.md).
