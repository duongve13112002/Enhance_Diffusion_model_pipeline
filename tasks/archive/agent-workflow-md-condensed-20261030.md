# docs/agent-workflow.md: sentence condensed 2026-10-30 (T-AUDIT-GATES, budget 6,000 characters)

Moved verbatim from "Guard hooks"; the same facts are owned by the [tools README](../../tools/agent-workflow/README.md#guard-hooks):

Also from "Orchestration flow", the "Worker limits" bullet text: profiles in `worker_profiles.json` (context window, nudges; `--profile`), `--mcp minimal`, tool allow and deny lists `TOOLS` / `DENIED_TOOLS` in `cli_worker.py`; no per-turn cost or time cap (510).

Hook table, events and registration: [tools README](../tools/agent-workflow/README.md#guard-hooks). In short: process kills by name or pattern are blocked (literal PIDs pass); shell writes only below `.tmp/`, `runs/`; worker Git is read-only; pytest only through `test_slot.py`; no multi-line interpreter code; a harness-error streak flags `[tool-broken]`; workers get a progress block and nudges; the PM gets a snapshot and re-injected agreements, with documents over budget reported.
