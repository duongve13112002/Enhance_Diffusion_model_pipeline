> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pre-Mortem Attack Catalogue: SQLite Driver Selection & Runtime Qualification

This pre-mortem catalogue evaluates the planned introduction of configurable SQLite driver selection (`stdlib` vs `pysqlite3` 0.6.1 embedding SQLite 3.53.4) across the image correction store modules:
- [`src/image_correction/correction_jobs.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__correction_jobs.py)
- [`src/image_correction/knowledge_store.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__knowledge_store.py)
- [`src/image_correction/gemini_call_ledger.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__gemini_call_ledger.py)
- [`src/image_correction/reference_retrieval.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__reference_retrieval.py)
- Supporting notes and manifests: [`files/docs__note__N061-sqlite-wal-reset-runtime.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/docs__note__N061-sqlite-wal-reset-runtime.md) and [`files/requirements.txt`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/requirements.txt).

---

## 1. Identity and Binding

### 1.1 Direct Standard Library Import Bypass (Split-Driver Process)
- **Class:** Identity and binding
- **Concrete Scenario:** The driver adapter is introduced, but one or more store modules or background threads retain direct `import sqlite3` (e.g. `reference_retrieval.py` or `gemini_call_ledger.py` is overlooked while updating `correction_jobs.py`).
- **Wrong Result:** A single process operates with split drivers: one store uses `pysqlite3` (linking SQLite 3.53.4) while another uses `sqlite3` (linking SQLite 3.49.1). Operations on shared or co-located databases run under two different SQLite C-runtimes simultaneously. Run evidence records that the system was running `pysqlite3`, but the vulnerable engine executed ledger or retrieval operations.
- **File and Line:** [`files/src__image_correction__reference_retrieval.py:11`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__reference_retrieval.py#L11), [`files/src__image_correction__gemini_call_ledger.py:8`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__gemini_call_ledger.py#L8), [`files/src__image_correction__correction_jobs.py:16`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__correction_jobs.py#L16), [`files/src__image_correction__knowledge_store.py:9`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__knowledge_store.py#L9).
- **Test:** AST and import linter test asserting that no module under `src/image_correction/` (except the unified driver adapter) imports `sqlite3` or `pysqlite3` directly; runtime integration test asserting that `store._connection().__class__.__module__` matches the configured driver across all four stores.

### 1.2 Telemetry Records Configured Name Rather Than Executed Binary Provenance
- **Class:** Identity and binding
- **Concrete Scenario:** Health endpoints and run evidence record `config.sqlite_driver` or read `sqlite3.sqlite_version` statically instead of querying the live connection with `SELECT sqlite_version(), sqlite_source_id()`.
- **Wrong Result:** False evidence trail: audit reports certify that fixed SQLite 3.53.4 ran, when in fact an unoverridden default or shadowed standard library engine ran SQLite 3.49.1.
- **File and Line:** [`files/docs__note__N061-sqlite-wal-reset-runtime.md:26-28`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/docs__note__N061-sqlite-wal-reset-runtime.md#L26-L28).
- **Test:** Verification test executing `SELECT sqlite_version()` on an active connection and asserting that health and run-evidence JSON payloads match the connection's live query return, failing if hardcoded or static module attributes are used.

### 1.3 Native Dynamic Linker Symbol Collision (`_sqlite3` vs `_pysqlite3`)
- **Class:** Identity and binding
- **Concrete Scenario:** On Linux or Windows, standard library `_sqlite3.so` / `_sqlite3.pyd` is loaded into memory (e.g. by another tool, profiler, or test runner) before `_pysqlite3.so`. The dynamic loader resolves symbols like `sqlite3_open_v2` or `sqlite3_step` from the already-loaded SQLite 3.49.1 shared object instead of `pysqlite3`'s embedded SQLite 3.53.4 static library.
- **Wrong Result:** Code imports `pysqlite3`, but the C-calls route to SQLite 3.49.1 C-functions in memory. Telemetry reports `pysqlite3`, but the system executes the bug-affected 3.49.1 engine.
- **File and Line:** [`files/docs__note__N061-sqlite-wal-reset-runtime.md:35`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/docs__note__N061-sqlite-wal-reset-runtime.md#L35).
- **Test:** In-process symbol isolation test importing `sqlite3`, then importing `pysqlite3`, creating a database in each, and asserting that `SELECT sqlite_version()` and `PRAGMA compile_options` return distinct, unpolluted versions and options for both connections.

### 1.4 Global `sys.modules` Monkeypatching Pollution
- **Class:** Identity and binding
- **Concrete Scenario:** To implement driver selection quickly, the adapter executes `sys.modules["sqlite3"] = pysqlite3`.
- **Wrong Result:** Global state pollution breaks standard library modules (e.g. `unittest`, profiling tools, logging handlers) or external packages that perform explicit C-type checks against `sqlite3.Connection` or expect stdlib-specific behavior.
- **File and Line:** [`BRIEF.md:8`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/BRIEF.md#L8).
- **Test:** Test asserting that `sys.modules["sqlite3"]` remains the unmodified standard library module when `pysqlite3` is selected, and that project modules consume the driver explicitly through the adapter object.

---

## 2. Exception and Type Identity Across Modules

### 2.1 `with suppress(sqlite3.OperationalError)` Fails to Catch `pysqlite3.OperationalError`
- **Class:** Exception and type identity
- **Concrete Scenario:** In `correction_jobs.py`, `_rollback()` suppresses `sqlite3.OperationalError` when rolling back aborted transactions. When running `pysqlite3`, the driver raises `pysqlite3.OperationalError`, which does not inherit from `sqlite3.OperationalError`.
- **Wrong Result:** `_rollback()` does not suppress the operational error. The secondary rollback exception escapes and overwrites the primary application exception, masking the root cause and crashing caller error recovery.
- **File and Line:** [`files/src__image_correction__correction_jobs.py:3653-3656`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__correction_jobs.py#L3653-L3656).
- **Test:** Unit test with `pysqlite3` where an invalid transaction triggers a rollback error; assert that `_rollback()` does not raise `pysqlite3.OperationalError` and that the original transaction exception propagates intact.

### 2.2 `except sqlite3.IntegrityError` Misses `pysqlite3.IntegrityError`
- **Class:** Exception and type identity
- **Concrete Scenario:** In `knowledge_store.py`, `create_versions()` catches `except (sqlite3.IntegrityError, KnowledgeContractError):` and maps it to `KnowledgeConflictError`. Under `pysqlite3`, a constraint violation raises `pysqlite3.IntegrityError`.
- **Wrong Result:** The exception is not caught by the specific handler and falls into `except BaseException:`, bubbling up as an unhandled `pysqlite3.IntegrityError`. HTTP callers receive a 500 Internal Server Error instead of the expected 409 Conflict with retry semantics.
- **File and Line:** [`files/src__image_correction__knowledge_store.py:519-524`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__knowledge_store.py#L519-L524), [`files/src__image_correction__gemini_call_ledger.py:478-482`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__gemini_call_ledger.py#L478-L482), [`files/src__image_correction__correction_jobs.py:2721-2725`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__correction_jobs.py#L2721-L2725).
- **Test:** Conflict injection test inserting a duplicate version ID under `pysqlite3`, asserting that `KnowledgeConflictError` is raised with the driver-independent causal chain.

### 2.3 `_is_sqlite_busy` Fails Due to Missing or Mismatched `sqlite_errorcode` / `SQLITE_BUSY`
- **Class:** Exception and type identity
- **Concrete Scenario:** `gemini_call_ledger.py` defines `_is_sqlite_busy(error: sqlite3.OperationalError)` checking `getattr(error, "sqlite_errorcode", None) & 0xFF == sqlite3.SQLITE_BUSY`. In `pysqlite3`, either `sqlite_errorcode` is not set on the exception instance or `pysqlite3.SQLITE_BUSY` differs / is not evaluated.
- **Wrong Result:** `_is_sqlite_busy` returns `False` during lock contention. The ledger immediately aborts bootstrap and reservation attempts with an uncaught `OperationalError` instead of performing bounded polling.
- **File and Line:** [`files/src__image_correction__gemini_call_ledger.py:660-663`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__gemini_call_ledger.py#L660-L663), [`files/src__image_correction__gemini_call_ledger.py:498-501`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__gemini_call_ledger.py#L498-L501), [`files/src__image_correction__gemini_call_ledger.py:672-675`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__gemini_call_ledger.py#L672-L675).
- **Test:** Test passing a simulated busy `pysqlite3.OperationalError` into `_is_sqlite_busy` and verifying it returns `True`; multi-process lock contention test asserting retry loop completes without premature termination.

### 2.4 `connection.in_transaction` Check Skips Rollback Under Autocommit (`isolation_level=None`)
- **Class:** Exception and type identity
- **Concrete Scenario:** `knowledge_store.py` runs with `isolation_level=None` and uses manual `connection.execute("BEGIN IMMEDIATE")`. In `_rollback()`, it guards rollback with `if connection.in_transaction: connection.execute("ROLLBACK")`. In `pysqlite3` under `isolation_level=None`, executing raw `BEGIN` does not update Python's internal `in_transaction` flag.
- **Wrong Result:** `connection.in_transaction` evaluates to `False`. The `ROLLBACK` statement is never issued, leaving the transaction active and holding SQLite write locks until the connection is closed, resulting in lock contention and dirty subsequent operations.
- **File and Line:** [`files/src__image_correction__knowledge_store.py:1503-1506`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__knowledge_store.py#L1503-L1506), [`files/src__image_correction__knowledge_store.py:634`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__knowledge_store.py#L634), [`files/src__image_correction__knowledge_store.py:406`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__knowledge_store.py#L406).
- **Test:** Test with `pysqlite3` executing `BEGIN IMMEDIATE` with `isolation_level=None`, raising an error, executing `_rollback(conn)`, and asserting via `PRAGMA transaction_state` that no transaction remains open.

### 2.5 Progress Handler Cancellation Escapes Generic `sqlite3.Error`
- **Class:** Exception and type identity
- **Concrete Scenario:** `reference_retrieval.py` installs a progress handler via `connection.set_progress_handler` and catches `except sqlite3.Error:` to convert cancellation and deadlines into `HybridRetrievalTimeoutError` or `HybridRetrievalError`.
- **Wrong Result:** Under `pysqlite3`, interrupting query execution raises `pysqlite3.OperationalError`. The handler `except sqlite3.Error:` does not catch it. The raw driver exception escapes, breaking cancellation handling and leaking temporary database files.
- **File and Line:** [`files/src__image_correction__reference_retrieval.py:643-670`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__reference_retrieval.py#L643-L670).
- **Test:** Test triggering cooperative cancellation under `pysqlite3` during a long retrieval query and asserting that `HybridRetrievalTimeoutError` is raised and the temporary database file is deleted.

### 2.6 Divergent `Row` Factory, Adapter, and Converter Registries
- **Class:** Exception and type identity
- **Concrete Scenario:** Code sets `connection.row_factory = sqlite3.Row`, passes rows to functions expecting `pysqlite3.Row`, or relies on type adapters registered globally on `sqlite3` (e.g. `sqlite3.register_adapter`, `detect_types=sqlite3.PARSE_DECLTYPES`).
- **Wrong Result:** `pysqlite3` maintains an entirely separate adapter/converter registry and distinct `Row` type. Custom datatypes are not converted or fail with `InterfaceError: Error binding parameter`, and `isinstance(row, sqlite3.Row)` checks return `False`.
- **File and Line:** [`files/src__image_correction__correction_jobs.py:3413-3428`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__correction_jobs.py#L3413-L3428), [`files/src__image_correction__reference_retrieval.py:648-652`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__reference_retrieval.py#L648-L652).
- **Test:** Test registering and executing round-trip serialization of datatypes and tuple/Row access through the adapter interface under both drivers.

### 2.7 Cross-Driver Incompatibility in `Connection.backup`
- **Class:** Exception and type identity
- **Concrete Scenario:** A backup or test snapshot utility calls `source_conn.backup(target_conn)` where one connection is `sqlite3.Connection` and the other is `pysqlite3.Connection`.
- **Wrong Result:** The C-level backup implementation checks type equality and raises `TypeError: argument 1 must be sqlite3.Connection, not pysqlite3.Connection`.
- **File and Line:** [`BRIEF.md:8`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/BRIEF.md#L8).
- **Test:** Test executing backup routine between two connections instantiated by the driver adapter, verifying that backup succeeds without type mismatch.

### 2.8 Authorizer Callback Constants (`sqlite3.SQLITE_*` vs `pysqlite3.SQLITE_*`)
- **Class:** Exception and type identity
- **Concrete Scenario:** A3 attempt 8 adds SQLite authorizer instrumentation in tests (`set_authorizer`). Callbacks return integer constants such as `SQLITE_OK`, `SQLITE_DENY`.
- **Wrong Result:** If test fixtures import constants from `sqlite3` while the connection is provided by `pysqlite3`, or if action codes differ, authorizer checks misfire, either denying valid queries or failing to test authorization boundaries.
- **File and Line:** [`BRIEF.md:11`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/BRIEF.md#L11).
- **Test:** Test verifying that test authorizers use action codes and return codes exported dynamically by the active driver adapter.

---

## 3. Concurrency and Lifecycle

### 3.1 Mixed Drivers on One Database File Across Processes Triggering WAL-Reset Corruption
- **Class:** Concurrency and lifecycle
- **Concrete Scenario:** The primary service process runs `pysqlite3` (3.53.4), but a concurrent worker, CLI utility, or background daemon opens the same database file using stdlib `sqlite3` (3.49.1). Both processes operate in WAL mode.
- **Wrong Result:** SQLite 3.49.1 executes a WAL reset or checkpoint while the 3.53.4 process writes. The unpatched 3.49.1 engine corrupts the WAL index, destroying database pages for both processes. Running the fixed driver in one process provides zero protection if any other process on the file runs the vulnerable engine.
- **File and Line:** [`files/docs__note__N061-sqlite-wal-reset-runtime.md:15-18, 54-56`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/docs__note__N061-sqlite-wal-reset-runtime.md#L15-L18), [`files/src__image_correction__correction_jobs.py:439-440`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__correction_jobs.py#L439-L440).
- **Test:** Multi-process test where two processes open the same database; an environment/lock assertion verifies that both processes run SQLite >= 3.51.3 and fails closed before opening if any process has an unapproved runtime.

### 3.2 GIL Deadlock During Busy Handler Sleep
- **Class:** Concurrency and lifecycle
- **Concrete Scenario:** `pysqlite3` is compiled without releasing the GIL inside its busy handler callback or C-level busy loop (`sqlite3_busy_timeout`), or Python-level polling in `_enable_wal_before_deadline` starves concurrent threads.
- **Wrong Result:** A thread waiting for a lock retains the GIL, preventing the thread holding the lock from completing its transaction and committing. The process deadlocks until the busy timeout expires.
- **File and Line:** [`files/src__image_correction__gemini_call_ledger.py:669-685`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__gemini_call_ledger.py#L669-L685), [`files/src__image_correction__knowledge_store.py:640`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__knowledge_store.py#L640).
- **Test:** Multi-threaded stress test with 10 threads running concurrent `BEGIN IMMEDIATE` writes through `pysqlite3` under saturated conditions, asserting that all threads complete within 5 seconds without timeout.

### 3.3 Prepared Statement Cache Leaks Blocking WAL Checkpoint and File Deletion
- **Class:** Concurrency and lifecycle
- **Concrete Scenario:** `pysqlite3` caches prepared statements internally. If statement objects are not explicitly finalized upon connection context exit, SQLite considers reader locks active in the WAL index (`-shm`).
- **Wrong Result:** Automatic and passive WAL checkpoints fail (`SQLITE_LOCKED`). The WAL file grows without bound, and on Windows, active handles prevent unlinking or renaming temporary database files during test teardown.
- **File and Line:** [`files/src__image_correction__reference_retrieval.py:672-676`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__reference_retrieval.py#L672-L676), [`files/src__image_correction__correction_jobs.py:2607-2609`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__correction_jobs.py#L2607-L2609).
- **Test:** Test executing 500 transactions under `pysqlite3`, followed by `PRAGMA wal_checkpoint(TRUNCATE)`, asserting that the `-wal` file size truncates to 0 bytes and that no open file handles remain after closing.

### 3.4 Nested or Implicit Transaction Conflict with `BEGIN IMMEDIATE`
- **Class:** Concurrency and lifecycle
- **Concrete Scenario:** With `isolation_level=None`, `correction_jobs.py` and `gemini_call_ledger.py` issue manual `connection.execute("BEGIN IMMEDIATE")`. In some pysqlite builds, if an internal statement executes before `BEGIN IMMEDIATE`, the driver starts an implicit transaction.
- **Wrong Result:** Executing `BEGIN IMMEDIATE` fails with `OperationalError: cannot start a transaction within a transaction`. All reservations and write transactions fail immediately.
- **File and Line:** [`files/src__image_correction__gemini_call_ledger.py:703`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__gemini_call_ledger.py#L703), [`files/src__image_correction__correction_jobs.py:2924`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__correction_jobs.py#L2924).
- **Test:** Test executing `connect(isolation_level=None) -> execute("BEGIN IMMEDIATE") -> commit` across 100 iterations under `pysqlite3`, verifying clean transaction boundaries without nesting errors.

---

## 4. Protocol and Platform

### 4.1 Missing Windows Wheel for `pysqlite3==0.6.1` Causing Build Failures
- **Class:** Protocol and platform
- **Concrete Scenario:** `requirements.txt` adds `pysqlite3==0.6.1`. While Linux has pre-built `manylinux` wheels, Windows `cp312_win_amd64` wheel is missing or unverified (as documented in N061 lines 35, 48).
- **Wrong Result:** On Windows, `pip install` falls back to building from source (`sdist`). Without Microsoft Visual C++ Build Tools installed, the installation crashes with `Microsoft Visual C++ 14.0 or greater is required`, breaking developer machines and Windows CI.
- **File and Line:** [`files/docs__note__N061-sqlite-wal-reset-runtime.md:35, 48`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/docs__note__N061-sqlite-wal-reset-runtime.md#L35), [`files/requirements.txt:1-22`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/requirements.txt#L1-L22).
- **Test:** Wheel qualification script that runs `python -m pip install --no-index --find-links <wheelhouse> pysqlite3` in a clean container/environment without compilers on both Windows and Linux.

### 4.2 Import Origin Violation (Loading from User-Site or System Python)
- **Class:** Protocol and platform
- **Concrete Scenario:** `pysqlite3` is not present in `.venv`, but is installed in the user's global site-packages (`~/.local/lib/...` or `%APPDATA%\Python\...`).
- **Wrong Result:** Direct violation of AGENTS.md rule 4 ("assert the image_correction import origin; disable user-site packages"). The system loads an unpinned, unverified native DLL from the user profile, breaking isolation and repeatability.
- **File and Line:** [`RULE[AGENTS.md] section 4`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/docs__note__N061-sqlite-wal-reset-runtime.md#L26).
- **Test:** Startup test asserting that `pysqlite3.__file__` resides strictly inside the active `sys.prefix` and that `site.ENABLE_USER_SITE` is `False`.

### 4.3 Missing FTS5 Extension in `pysqlite3` Binary Wheel
- **Class:** Protocol and platform
- **Concrete Scenario:** The pre-compiled `pysqlite3` wheel was built without `-DSQLITE_ENABLE_FTS5=1`.
- **Wrong Result:** `build_retrieval_snapshot()` in `reference_retrieval.py` executes `CREATE VIRTUAL TABLE search_index USING fts5(...)` and crashes with `sqlite3.OperationalError: no such module: fts5`, completely disabling lexical reference retrieval.
- **File and Line:** [`files/src__image_correction__reference_retrieval.py:251-253`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__reference_retrieval.py#L251-L253).
- **Test:** Driver feature smoke test executing `CREATE VIRTUAL TABLE _test_fts USING fts5(content)` and `SELECT bm25(...)` during driver initialization before serving traffic.

### 4.4 CI Asymmetry Masking Windows Driver Regressions
- **Class:** Protocol and platform
- **Concrete Scenario:** Push CI runs on Ubuntu 24.04, while Windows CI is manual dispatch. An update to the driver adapter passes on Linux because the manylinux wheel works, but introduces a Windows path normalization or DLL load error.
- **Wrong Result:** Broken Windows code is merged into main; Windows developers cannot run tests or initialize stores.
- **File and Line:** [`files/docs__note__N061-sqlite-wal-reset-runtime.md:27, 69`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/docs__note__N061-sqlite-wal-reset-runtime.md#L27).
- **Test:** Automated CI workflow validation ensuring the SQLite driver contract test suite is included in both Ubuntu and Windows CI test runs.

---

## 5. Configuration

### 5.1 Silent Fallback to `stdlib` When `pysqlite3` Import Fails
- **Class:** Configuration
- **Concrete Scenario:** The driver loader wraps the import in a permissive `try: import pysqlite3 as sqlite except ImportError: import sqlite3 as sqlite`.
- **Wrong Result:** If `pysqlite3` fails to load (due to missing wheel, corrupt DLL, or platform issue), the service silently drops back to vulnerable SQLite 3.49.1 without failing closed, violating BRIEF.md line 6 and AGENTS.md rule 5.
- **File and Line:** [`BRIEF.md:6`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/BRIEF.md#L6).
- **Test:** Mock test removing `pysqlite3` from `sys.modules` and simulating `ImportError`; assert that store initialization with `sqlite_driver="pysqlite3"` raises a fatal `ConfigurationError` and aborts.

### 5.2 Unvalidated Driver Configuration Strings
- **Class:** Configuration
- **Concrete Scenario:** The configuration loader accepts string values without strict schema validation, allowing `"pysqlite"`, `"PySQLite3"`, or `""`.
- **Wrong Result:** Unmatched driver string causes unhandled `KeyError` at runtime or falls back to an undocumented default.
- **File and Line:** [`BRIEF.md:6`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/BRIEF.md#L6).
- **Test:** Pydantic schema validation test asserting that `correction.store.sqlite_driver` accepts only `Literal["stdlib", "pysqlite3"]` and rejects all case variations and unknown strings.

### 5.3 Default Configuration Silently Runs Vulnerable Engine
- **Class:** Configuration
- **Concrete Scenario:** Default configuration sets `sqlite_driver = "stdlib"`. The application starts on a system linking SQLite 3.49.1 without warning.
- **Wrong Result:** Production deployments default to running an engine vulnerable to WAL-reset corruption.
- **File and Line:** [`BRIEF.md:6-7`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/BRIEF.md#L6-L7), [`files/docs__note__N061-sqlite-wal-reset-runtime.md:26`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/docs__note__N061-sqlite-wal-reset-runtime.md#L26).
- **Test:** Configuration test asserting that if `sqlite_driver == "stdlib"` and the linked SQLite version is < 3.51.3, startup raises an error unless an explicit override flag `allow_unfixed_sqlite: true` is provided.

### 5.4 Driver Config Not Propagated to Subprocesses / Worker Threads
- **Class:** Configuration
- **Concrete Scenario:** The main service parses `correction.store.sqlite_driver = "pysqlite3"`, but spawned worker processes construct stores from default configuration values.
- **Wrong Result:** Main service uses `pysqlite3` while workers use `stdlib`, resulting in mixed-driver corruption on the same database files.
- **File and Line:** [`files/src__image_correction__correction_jobs.py:450-456`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__correction_jobs.py#L450-L456).
- **Test:** End-to-end integration test asserting that worker subprocesses report the exact same driver module and SQLite version as the parent process.

---

## 6. Migration and Existing Data

### 6.1 Concurrent Migration Race Between A3/A8 and Driver Migration
- **Class:** Migration and existing data
- **Concrete Scenario:** A3 attempt 8 is concurrently migrating `correction_jobs.py` schema from version 7 to 8. The driver update changes how connections execute scripts or manages DDL transaction autocommit.
- **Wrong Result:** In `_initialize()`, `executescript()` runs DDL statements. If transaction state or locking differs in `pysqlite3`, concurrent openers fail with `OperationalError: database is locked` or leave partially applied schema migrations.
- **File and Line:** [`files/src__image_correction__correction_jobs.py:2968-3158`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__correction_jobs.py#L2968-L3158), [`BRIEF.md:11`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/BRIEF.md#L11).
- **Test:** Concurrency test with 5 concurrent processes attempting initialization and schema 7->8 migration on a new database file under `pysqlite3`.

### 6.2 `UPDATE ... RETURNING` Return Type Discrepancies in Commit Generation
- **Class:** Migration and existing data
- **Concrete Scenario:** All three stores use `UPDATE ... RETURNING commit_generation` to track monotonic commits. If `pysqlite3` returns integer values as strings or custom objects rather than native `int`.
- **Wrong Result:** Type checks fail: `type(row[0]) is not int` raises `CorrectionJobStoreError("correction database generation is unavailable")`, rejecting valid commits.
- **File and Line:** [`files/src__image_correction__correction_jobs.py:2707-2713`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__correction_jobs.py#L2707-L2713), [`files/src__image_correction__gemini_call_ledger.py:464-470`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__gemini_call_ledger.py#L464-L470), [`files/src__image_correction__knowledge_store.py:503-511`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__knowledge_store.py#L503-L511).
- **Test:** Test asserting that `RETURNING` queries executed via the driver adapter return Python `int` instances.

### 6.3 Database Header / WAL Incompatibility on Pre-existing Store Files
- **Class:** Migration and existing data
- **Concrete Scenario:** Existing job and ledger databases created under SQLite 3.49.1 are opened by SQLite 3.53.4.
- **Wrong Result:** If SQLite 3.53.4 modifies WAL header flags or checkpoint states such that an older utility or rollback mechanism can no longer inspect them, or if existing uncheckpointed WAL frames from 3.49.1 fail recovery in 3.53.4.
- **File and Line:** [`files/src__image_correction__correction_jobs.py:2965-2968`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__correction_jobs.py#L2965-L2968).
- **Test:** Migration fixture test loading database and WAL files generated by SQLite 3.49.1, verifying that `pysqlite3` recovers all committed records and executes clean checkpoints.

---

## 7. Failure Paths

### 7.1 Lexicographical String Comparison in Minimum Version Gate
- **Class:** Failure paths
- **Concrete Scenario:** The minimum SQLite version gate checks:
  `sqlite_version >= "3.51.3"`.
- **Wrong Result:** Lexicographical string comparison evaluates `"3.9.0" >= "3.51.3"` as `True` (since `'9' > '5'`), while fixed backport `"3.50.7"` (documented in N061 line 15) evaluates as `False`. The version gate admits vulnerable versions and blocks valid fixed backports.
- **File and Line:** [`BRIEF.md:7`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/BRIEF.md#L7), [`files/docs__note__N061-sqlite-wal-reset-runtime.md:15`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/docs__note__N061-sqlite-wal-reset-runtime.md#L15).
- **Test:** Unit test for the version gate testing tuple parsing across edge cases:
  - `3.49.1` -> FAIL
  - `3.51.2` -> FAIL
  - `3.51.3` -> PASS
  - `3.53.4` -> PASS
  - `3.50.7` -> PASS (fixed backport)
  - `3.44.6` -> PASS (fixed backport)
  - `3.9.0` -> FAIL

### 7.2 Database File Opened Before Version Gate Assertion
- **Class:** Failure paths
- **Concrete Scenario:** The store creates the physical connection and enables WAL mode before evaluating the minimum SQLite version gate.
- **Wrong Result:** On a vulnerable SQLite runtime, opening the file and enabling WAL touches the WAL index (`-shm`) and can trigger WAL-reset corruption before the version gate raises an exception.
- **File and Line:** [`files/src__image_correction__correction_jobs.py:2592-2605`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__correction_jobs.py#L2592-L2605), [`files/src__image_correction__gemini_call_ledger.py:336-353`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/files/src__image_correction__gemini_call_ledger.py#L336-L353).
- **Test:** Test asserting that the version gate runs at module initialization / adapter factory invocation, prior to any file I/O or `connect()` call.

### 7.3 Unaudited Risk Override in Production
- **Class:** Failure paths
- **Concrete Scenario:** An operator enables `allow_unfixed_sqlite: true` to bypass the version gate on a machine with SQLite 3.49.1, but health and run-evidence logs do not flag the bypass.
- **Wrong Result:** The system operates in an unsafe state without visible audit indicators, violating AGENTS.md rules on truthful run evidence.
- **File and Line:** [`BRIEF.md:7`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/BRIEF.md#L7).
- **Test:** Test verifying that when `allow_unfixed_sqlite=True`, health checks return `status: degraded` with an explicit risk warning, and run evidence documents the risk override.

### 7.4 Driver Import Failure Crashes Health Reporting
- **Class:** Failure paths
- **Concrete Scenario:** The health inspection endpoint invokes the driver adapter to report SQLite status. When `pysqlite3` fails to import, the health check raises an unhandled exception instead of returning a structured degraded payload.
- **Wrong Result:** Health monitoring crashes with HTTP 500 or broken socket instead of returning diagnostic information explaining that the driver failed to load.
- **File and Line:** [`BRIEF.md:6`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/sqlite-driver-premortem-g/BRIEF.md#L6).
- **Test:** Test asserting that the health check catches driver import failures and returns a valid JSON diagnostic payload with HTTP 503.

---

## Fail-Closed Invariants for Implementation

The implementer should design to the following non-negotiable fail-closed invariants:

1. **Single Chokepoint Adapter:** All database connections, cursors, types, and exceptions must be acquired exclusively through a central adapter module (e.g. `image_correction.sqlite_driver`). Direct imports of `sqlite3` or `pysqlite3` in any store module are prohibited.
2. **Unified Exception and Type Mapping:** The driver adapter must expose a driver-agnostic exception hierarchy (`OperationalError`, `IntegrityError`, `DatabaseError`, etc.) and constants (`SQLITE_BUSY`, `SQLITE_OK`, etc.). Store code must catch and use adapter attributes, never raw `sqlite3.*` classes.
3. **Pre-Open Numeric Version Gate:** The minimum SQLite version gate (requiring `>= (3, 51, 3)` or approved backports `(3, 44, 6)` / `(3, 50, 7)`) must evaluate via parsed integer tuples before opening any database file path.
4. **Zero Silent Fallbacks:** If `pysqlite3` is configured and cannot be imported or qualified, startup must fail closed immediately with a fatal configuration error. Silent fallback to `stdlib` is strictly forbidden.
5. **Live Evidence Verification:** Health and run evidence must reflect live query results (`SELECT sqlite_version(), sqlite_source_id()`), the driver module name, and the driver file path, never trusting static configuration strings.
6. **Feature Qualification Probe:** Before serving requests, the adapter must qualify the loaded driver via an in-memory database probe for required capabilities: `WAL` mode, `FTS5`, `bm25()`, and `UPDATE ... RETURNING`.
7. **Cross-Platform Manifest Parity:** The pinned wheel for `pysqlite3` must be qualified and verified (hashes, sizes, and embedded SQLite version) for both `win_amd64` and `manylinux` before modifying dependency manifests or CI workflows.
