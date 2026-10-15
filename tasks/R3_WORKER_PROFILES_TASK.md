# R3-WORKER-PROFILES: per-role CLI worker settings (decision 379)

User: "tui khuyến khích cho agent dev context cỡ từ 200k-400k tùy theo task nha và thời gian promp caching phù hợp nha ... nói chung ko dc harcode linh hoạt để tiết kiệm usuage".

## Goal

`tools/agent-workflow/cli_worker.py start --profile <role>` takes compaction window, context-nudge thresholds and cache TTL (and optionally model and effort) from `tools/agent-workflow/worker_profiles.json`; any explicit flag overrides the profile value; no single hardcoded default for these settings remains in `cli_worker.py` for a start that names a profile.

## Profiles (decision 379)

| Role | autocompact | ctx-nudge | cache TTL |
|---|---|---|---|
| dev-large | 400000 | 300000,360000 | 1h |
| dev-medium | 300000 | 220000,270000 | 1h |
| dev-small | 200000 | 150000,180000 | 1h |
| review | 250000 | 180000 | 1h |
| spike | 300000 | 220000 | 1h |
| scout | 150000 | 120000 | 5m |
| helper | 150000 | 120000 | 5m |

## Done looks like

- `worker_profiles.json` holds the 7 roles; the loader validates each field with the existing validators (`validate_autocompact_window`, `validate_ctx_nudge`, TTL choices) and refuses an unknown role, a missing field, an unknown key and a nudge not below the window, naming the role and field.
- `start --profile dev-large` with no window/nudge/TTL flags records 400000 / 300000,360000 / 1h in the worker registry; `start --profile dev-large --autocompact-window 350000` records 350000 (override test); `status` shows the profile name.
- Behaviour without `--profile` is unchanged for this task (decision: keep compatibility; a later change may require it), but `--help` and the README say profiles are the normal path.
- `tools/agent-workflow/README.md` and `CLAUDE_CLI_SUBAGENTS.md` (the CLI subagent doc) list the roles and the override rule; `tasks/PM_POLICY.md` CLI-worker section points to the file (PM edits PM_POLICY at integration; you only propose the line in the task file).
- Tests in the existing cli_worker test module(s) (find them with Grep): load, refusal per invalid case, override, registry content; no real `claude` process is started (use the module's existing doubles).

## Step 0 (decision 336)

Unknowns, at most 5 ranked questions, short plan with the finish line above; then continue unless a question changes behaviour the user sees (then stop and ask in the task file).

## Limits

No network, no GPU, no paid calls, no installs. Targeted tests only through the limiter. No git writes.
