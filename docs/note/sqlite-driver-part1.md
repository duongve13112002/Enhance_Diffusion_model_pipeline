# SQLite driver selection, part 1

Purpose: explicit DB-API selection and truthful live engine provenance (decisions 176b/177).
Usage: configure each owning store/ledger policy; see [task evidence](../../tasks/R3_SQLITE_DRIVER_TASK.md).
Verification: Windows CPU native adapter/store probes, config/evidence tests, static checks and four targeted mutants passed; see the task for the inherited timing-test residual. Both approved wheel hashes and the installed Windows native binary were verified. Linux/CI execution and correction-job part 2 remain unqualified.

## Policy and deployment

- Required fields: `sqlite_driver` (`stdlib` or `pysqlite3`), `sqlite_minimum_version` (numeric triplet), `sqlite_accepted_risk` (null or nonblank operator reason).
- Owners: `knowledge.store` (also retrieval snapshots), `correction.store` (reserved for part 2), `requirement_planner` (Gemini shared ledger), `vlm_diagnostic` (diagnostic ledger). Every shipped non-null owner selects pysqlite3 / 3.51.3 / null explicitly.
- A real in-memory connection qualifies the selected engine before store paths are created. Every file connection is remeasured and must match that identity. Import/setup errors fail precisely; no fallback or sys.modules replacement.
- The configured minimum and the WAL-reset fix are independent checks. Fixed backports 3.44.6+ within 3.44 and 3.50.7+ within 3.50 qualify the fix but require an explicitly lowered minimum. Risk acceptance bypasses the minimum/fix checks, never malformed identity. Health reports degradation and evidence records the reason.
- Stores retain their existing journal/transaction/path/concurrency/schema rules. No model/device/inference settings change.
- Module DB-API version (2.6.0 here), distribution version (pysqlite3 0.6.1), engine version and source ID are distinct facts. Engine facts come from SELECT sqlite_version(), sqlite_source_id(); telemetry never substitutes a static module attribute.
- Reference, diagnostic and Gemini live reports record the Gemini ledger engine; diagnostic manifests also include it. The correction-job engine is still unwired. Hash inventories include sqlite_driver.py; prior implementation-hashed evidence is stale.

## Primary evidence and experiment limits

Reuse [N061](N061-sqlite-wal-reset-runtime.md), currently on `r3-a3-20261007` and arriving with A3; this change does not copy it. Its artifact uncertainty was superseded by the user's verified wheel decision and the installed 0.6.1 Windows experiment. Its upstream WAL fix findings remain the research basis.

Canonical read-only CPython 3.12.10 on Windows loads stdlib SQLite 3.49.1 and pysqlite3 SQLite 3.53.4. Importing stdlib first does not change either live source/version; both engines set in_transaction after explicit BEGIN IMMEDIATE with isolation_level=None and clear it after rollback. Those pre-mortem hypotheses are rejected for this Windows build, with Linux import-order qualification pending.

Two spawned processes (one per driver) write/checkpoint the same WAL file: 60 total writes survive and integrity_check is ok. This is a bounded interoperability probe, not reproduction or absence-proof of the rare WAL-reset race. An unfixed process can still compromise a shared file; part 2 and all-process/platform qualification remain R3 release gates.

The pinned wheels expose FTS5, selected-driver exceptions/codes, Row, progress handler, authorizer and same-driver backup. Separate DB-API exception/Connection/Row types must never be substituted across drivers.
