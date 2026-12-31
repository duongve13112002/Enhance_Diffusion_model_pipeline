> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 ledger cutover 649 (decisions 664, 669; R-261)

Live PM step, run by a CLI worker in the root checkout. Runbook source: [R3_WINDOW_ESC_664_TASK.md](R3_WINDOW_ESC_664_TASK.md#handoff--pm-cutover-runbook-s-f5).

## Scope

- Ledger: `runs/claude-provider/store-transfer-649.sqlite3` (94,208 B, 1 reader reservation `succeeded`, measured by the PM's demo task earlier on 2026-11-22) and its witness pin, if any.
- Legacy budget digest declared in the four 649 overlays: `75ba40e13e13f8f70ec558a898e9d2d5278f3c5aa16cea0c8da9acc0b87bcbf7`; target projection `8f67411d...` (full value from the overlays and `claude_window_budget_hash`).
- No provider call, no network, no GPU. The cutover is the metadata change done by one writable `ClaudeCallLedger` open.

## Worker record

### Step 0 (decision 336)

- **Unknowns (ranked):** (1) whether any service process runs now (measured in step 1); (2) where the witness pin of `store-transfer-649` lives (no `*.witness` file beside it at start: `ls runs/claude-provider/store-transfer-649*` showed only the sqlite file; the code decides the pin path); (3) whether stored `budget_sha256` equals the derived legacy digest; (4) which overlay chain the four services use; (5) `-wal`/`-shm` presence at start (none listed).
- **Plan:** process check -> byte backup + hashes + read-only counts -> hash check with `claude_window_budget_hash` -> one writable open (`ClaudeCallLedger` only) -> offline verify + preflight with 4 profiles -> clean `.tmp/cutover649/` except `backup/`.
- **Finish line:** stored `budget_sha256` == target, `budget_binding_origin` == legacy, same instance id/path, reservation counts unchanged, pin matches, 4 of 4 profiles open read-only, and bytes written recorded. Any mismatch/refusal: stop, report, leave ledger as is.

## Worker record

### Steps and measured values (2026-11-22, root checkout, project `.venv`, `-B -I`; `-I` ignores `PYTHONPATH`, so each script inserts `<root>/src` into `sys.path` and asserts the `image_correction` origin)

1. **Process check** (`.tmp/cutover649/proc_check.ps1`): 15 processes carry the project root in their command line: cli_worker 25252, 20052, 76308, 94576; codex 42392; test_slot 110752, 114144, 26928, 107568, 26144 (26144 is this session's own claude.exe, parent 20052); test-run 61732, 56192; xdist workers 22448, 59428; plus 39772 (the check's own PowerShell, gone afterwards). No knowledge-serve, editor, generation or correction service, no listening port owned by any of them, PID 27160 absent. Nothing stopped.
2. **Backup** (`backup_and_read.py`): `runs/claude-provider/store-transfer-649.sqlite3` 94,208 B, SHA-256 `3807c2574ee04deef9657399a06b1862688c1feec5b059d3873a497214bf8720`, copy equal, in `.tmp/cutover649/backup/`. No `-wal`, `-shm`, `-journal` file (journal_mode `delete`); no witness pin existed (`runs/.claude-named-window-store-transfer-649.pin` absent; code `_named_pin_path`). Meta before: `budget_sha256=75ba40e1...bcbf7`, `instance_id=7db65ca45e7e4a56a950bcae90f9cd97`, `ledger_path=runs/claude-provider/store-transfer-649.sqlite3`, `schema_version=2` (no origin key). Reservations: reader/succeeded 1 (total 1).
3. **Digests** (`digest_check.py`, `claude_window_budget_hash`, profiles composed as `tests/unit/test_demo_overlay_655.py` does: both 8 GB bases + demo overlay, and `configs/vast/flow-profiles.json` recipes with `configs/dev.yaml` standing in for the "rendered" base): all five composed profiles give target `8f67411d94d680c3b3df168f1c2a7b92e5987910455a4d48b7413ca2de903e4b`, derived legacy `75ba40e13e13f8f70ec558a898e9d2d5278f3c5aa16cea0c8da9acc0b87bcbf7` == stored == declared `budget_binding_migration_from_sha256`.
4. **One writable open** (`open_once.py`, profile `vast/edit-config`, `ClaudeCallLedger(ProjectPaths(root), settings)` once; no reserve, no client): opened, instance `7db65ca4...` unchanged.
5. **Verify** (`verify.py`, `mode=ro`): `budget_sha256=8f67411d...903e4b` == target; `budget_binding_origin=75ba40e1...bcbf7` == legacy; instance id, `ledger_path`, `schema_version` unchanged; reservations reader/succeeded 1; pin created by the cutover open (`_check_named_pin(create=True)`), 81 B, content `<instance id>\n<ledger_path>\n`, SHA-256 `4018a31812e58093f98bc5ce67a917dac41169ddaa9810712ede96bf81d352df`, equals the expected bytes. `require_store_transfer_window` (read-only reader preflight, `attempts=1` = `1 + sdk_max_retries`, `sdk_max_retries: 0` in every base) returned PASS for all five composed profiles (demo r3-gen-8gb, demo r3-gen-8gb-correction, vast edit-config, vast generation-config, vast knowledge-service); no refusal.
6. **Cleanup:** nothing besides `backup/` and the six scripts was left in `.tmp/cutover649/` (no scratch, no bytecode). Bytes written: pin 81 B; ledger file stays 94,208 B with new SHA-256 `b81f9144f1397ba4bda07d3788fe1dfa9260b266fe4ca071d45d2d006d4cf00e` (two metadata changes: one UPDATE, one INSERT); backup 94,208 B; scripts and this file's text extra. Total about 0.0002 GB. No provider call, no network, no GPU, no client constructed.

| Value | Before | After |
|---|---|---|
| `budget_sha256` | `75ba40e1...bcbf7` | `8f67411d...903e4b` |
| `budget_binding_origin` | absent | `75ba40e1...bcbf7` |
| instance id | `7db65ca45e7e4a56a950bcae90f9cd97` | same |
| reservations | reader/succeeded 1 | reader/succeeded 1 |
| witness pin | absent | present, 81 B, matches |
| ledger SHA-256 | `3807c257...8720` | `b81f9144...f00e` |

Deviation to note: the vast profiles were composed from `configs/dev.yaml` (the test's stand-in), not from a freshly rendered Vast profile; the ledger digest was identical across all five, so the ledger block does not depend on that base.

- **Current status:** DONE. Ledger cut over to decision 669 binding; all five profiles pass the read-only preflight.
- **What was already done:** steps 1-6 above; the backup is in `.tmp/cutover649/backup/` (evidence until the PM deletes it).
- **What the next agent must do:** the PM may resume the four services; delete `.tmp/cutover649/backup/` when the evidence is no longer needed.
- **What must not be repeated:** no second writable open or cutover; do not restore the backup over the migrated ledger (the pin now binds this instance).
