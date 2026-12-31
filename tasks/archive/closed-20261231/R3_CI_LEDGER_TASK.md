> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-CI-LEDGER: Ubuntu-only failure of the locked-ledger test

Requirement: R-261 (the budget cap holds under concurrency; no cap bypass).
Failing run: Ubuntu CI 40715451381 (root `9f77b5bd`), `tests/unit/test_gemini_vlm_ledger.py:902` `Failed: DID NOT RAISE GeminiVlmLedgerError` in `test_a_locked_ledger_refuses_the_reservation_and_admits_nothing`.
The fix was applied on root `r3-batch-20261011` by the PM. The implementer was dev-sonnet-02.

## Research evidence

| Question | Answer | Source | Kind |
|---|---|---|---|
| Does the holder open the same file the ledger opens? | Yes, `runs/gemini-vlm/call-ledger.sqlite3` under `ProjectPaths(project_tmp)`. No symlink is in play. | `gemini_vlm_ledger.py` `__init__`/`_transaction`; `gemini_vlm_fixtures.py:27,98` | code inspection |
| Same SQLite library? | **No.** The fixture profile sets `sqlite_driver: "pysqlite3"`, so the ledger uses pysqlite3's own SQLite. The holder used stdlib `sqlite3`. | `gemini_vlm_fixtures.py:95`; `sqlite_driver.py` | code inspection |
| Journal mode / pragmas? | None set. The default rollback journal is used on both sides. | `sqlite_driver.py` `connect` | code inspection |
| 1 ms timeout? | 0.001 s, passed as the sqlite `timeout`. It only shortens the wait. | `wait_limits.py` | code inspection |
| Can `BEGIN IMMEDIATE` succeed beside another RESERVED holder? | Not within one library. Across two SQLite copies in one process on unix it can: POSIX advisory locks are per process, and each copy keeps its own lock table. Windows `LockFileEx` locks are per handle, which explains Windows green and Ubuntu red. | sqlite.org/howtocorrupt.html sections 2.2 and 2.3; sqlite.org/lockingv3.html | documented behaviour |
| xdist race? | No. `project_tmp` is a per-test directory. | `tests/conftest.py` | code inspection |
| Known hazard in the repo? | Yes. `test_claude_escalation.py:857-860` holds the lock through the store's own driver for this reason. | code | code inspection |

The causal chain is `reasoned` from the documentation, not reproduced (there is no Linux host).

## Verdict

This is a test defect, not a product defect. Every ledger connection goes through the one `SqliteDriver` selected by `ledger.sqlite_driver`. Cross-process exclusion is covered by the spawned-process race tests (`race_worker`).

## Change

The holder in the test is now `ledger._sqlite.connect(...)` instead of stdlib `sqlite3.connect(...)`, with a two-line comment. The assertion is unchanged and the test is not skipped.

## Checks

- **Tests:** `test_slot.py -- pytest tests/unit/test_gemini_vlm_ledger.py -n 2` gave 106 passed.
- **Mutants:**
  - (A) the holder never runs `BEGIN IMMEDIATE`: killed;
  - (B) the product replaces `BEGIN IMMEDIATE` with `SELECT 1`: killed.
- **Lint and types:** `ruff check` and `ruff format --check` are clean. mypy reports 47 errors before and after; tests are outside the typed scope.
- **Not run:** Ubuntu CI, which is the next push.

## Configuration audit

| Row | Value | Class |
|---|---|---|
| Ledger SQLite driver | profile `ledger.sqlite_driver` | configurable; unchanged |
| Busy timeout | profile `ledger.busy_timeout_ms` | configurable; unchanged |
| Holder library | the ledger's own `SqliteDriver` | test-only |

Configuration impact: None. This is a test-only change, and no runtime setting was touched.
