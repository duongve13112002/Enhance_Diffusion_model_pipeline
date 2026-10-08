# N061: SQLite WAL-reset fix and runtime options

Status: research complete; runtime and cross-platform qualification pending. Created 2026-10-08. No runtime code, tests, dependencies, installs, commits or pushes were changed.

## Question and purpose

Determine whether SQLite's WAL-reset corruption bug applies to the SQLite authority-arbitration design in `tasks/R3_A3_A8_DESIGN_RESEARCH_ASTRA.md` (E21), identify the project's journal mode and known Python/CI SQLite versions, and compare safe ways to obtain a fixed runtime. The decision affects the A3/A8 implementation's approved SQLite runtime and Windows/Ubuntu qualification.

Evidence labels: **documented** means primary documentation/release metadata; **inspected** means project source/workflow inspection or an attempted local command; **assumption** marks an inference.

## Findings

### Bug range and conditions

- **Documented:** SQLite's WAL page says the bug is likely present from SQLite 3.7.0 through 3.51.2 inclusive. It is fixed in 3.51.3 and later, with backports 3.44.6 and 3.50.7. Thus 3.49.1 is affected. [WAL-reset bug](https://www.sqlite.org/wal.html#walreset); [3.51.3 release notes](https://www.sqlite.org/releaselog/3_51_3.html).
- **Documented:** It requires WAL mode, at least two connections to the same database file in separate threads or processes, and overlapping writes or checkpoints at the same instant. It is a rare timing-sensitive race. The cited SQLite page describes the WAL-reset bug specifically as a WAL-mode issue.
- **Documented/qualified:** The defect's stated precondition is WAL; rollback-journal modes such as `DELETE` and `TRUNCATE` do not use WAL reset and therefore avoid this specific bug. This does not establish that rollback mode is suitable for A3's concurrency/durability requirements or free of other SQLite bugs.

### Project journal mode and design dependency

- **Inspected:** `CorrectionJobStore` is described as a WAL store (`src/image_correction/correction_jobs.py:439`). Its initialization executes `PRAGMA journal_mode = WAL` and fails unless SQLite reports `wal` (`:2965-2967`). `journal_mode` reads the active PRAGMA (`:526-531`). Therefore it does not currently use `DELETE` or `TRUNCATE`.
- **Inspected:** A3/A8 proposes a private transaction-bound read view and `BEGIN IMMEDIATE` writer reservation in `correction_jobs.py`, reusing SQLite; E21 explicitly requires qualification on a runtime containing the fix. **Assumption:** The design's use of existing store and its WAL operating mode means WAL is the current implementation requirement unless the PM approves a journal-mode redesign. `BEGIN IMMEDIATE` itself is not equivalent to requiring WAL, but switching modes needs contention and process-schedule requalification; this research does not prove it safe or unnecessary.

### Runtime versions

- **Inspected:** The requested one-line command, `.venv\Scripts\python.exe -c "import sqlite3,sys;print(sys.version, sqlite3.sqlite_version)"`, was attempted in this worktree and could not run because `.venv\Scripts\python.exe` does not exist. Actual worktree Python/SQLite versions are therefore **not_run/unavailable**, not inferred.
- **Inspected:** `.github/workflows/cpu-ci.yml` uses `actions/setup-python` with `python-version: "3.12"`; automatic push/PR matrix is Ubuntu 24.04, while manual dispatch includes Windows latest and Ubuntu 24.04. It does not pin the patch release or SQLite library version. Consequently, exact Ubuntu and Windows CI SQLite versions cannot be established from the workflow alone; capture `sys.version` and `sqlite3.sqlite_version` in each actual CI run.
- **Documented:** CPython's sqlite3 module reports its underlying SQLite library version; it is linked/bundled according to how that interpreter was built. CPython's build notes identify SQLite as an external dependency, so Python's patch number alone is not proof of SQLite's version. [Python sqlite3 docs](https://docs.python.org/3.12/library/sqlite3.html); [CPython Windows build notes](https://github.com/python/cpython/blob/main/PCbuild/readme.txt). **Assumption:** A newer CPython patch might carry a newer SQLite in a given distributor build, but without exact release/build evidence and runtime measurement it cannot be treated as fixed.

### Runtime options (read-only research; none installed)

| Option | Evidence and tradeoff | Assessment |
|---|---|---|
| Newer Python 3.12 patch | Python patch releases do not, by themselves, prove their SQLite build version; system-linked and distributor builds can differ. The workflow's `3.12` selector floats. | Not safe as a standalone fix. Pin a tested interpreter build and assert SQLite >=3.51.3 or an approved fixed backport at startup/qualification. |
| `pysqlite3` wheel | PyPI `pysqlite3` documents a self-contained wheel using a statically linked SQLite and lists CPython 3.12 Windows x86-64 and Linux glibc x86-64 wheels for the current 0.6.1 release; it has one maintainer. The page does not state the exact SQLite version compiled into each wheel or a license field in the displayed metadata. [PyPI pysqlite3](https://pypi.org/project/pysqlite3/). | Viable candidate only after PM-approved dependency change, exact wheel/hash/source/license review, version assertion, import migration assessment, and Windows+Linux behavior tests. It is a distinct module, not a transparent replacement for stdlib `sqlite3`. |
| `pysqlite3-binary` wheel | PyPI 0.5.4.post2 states zlib/libpng license and has CPython 3.12 manylinux x86-64 wheel, but no Windows wheel in its published file list. Its latest shown release is Dec 3 2025 and PyPI marks beta/one maintainer; its SQLite is not demonstrated fixed by a version assertion on the package page. [PyPI pysqlite3-binary](https://pypi.org/project/pysqlite3-binary/). | Does not meet Windows+Linux portability as published and is not the smallest cross-platform route. Do not adopt without stronger artifact/version evidence. |
| `sqlean`-type package | No particular PyPI package was established here as a supported replacement SQLite runtime with a fixed core library and compatible Windows/Linux CPython 3.12 wheels. SQLite extensions are not necessarily a replacement for Python's linked SQLite core. | Not a qualified option on present evidence. |
| Switch to rollback journal | Avoids the stated WAL-specific defect, but changes current store behavior and must be evaluated against A3's cross-process reservation, locking, reader concurrency and recovery requirements. | Potential source-level workaround; not the smallest safe change without explicit design and process-schedule requalification. |

**Recommendation for PM:** Keep WAL and require a measured fixed SQLite runtime for both supported OSes. The smallest safe operational change is to select/qualify a CPython distribution/build whose actual `sqlite3.sqlite_version` is >=3.51.3 (or exact approved fixed backport), assert/report that version in the qualification evidence, and ensure CI and deployment use the same controlled build. A newer CPython patch alone is insufficient; if a reproducible suitable interpreter build cannot be selected for both OSes, PM may evaluate `pysqlite3` as a separately approved dependency, but not assume the wheel is safe until its embedded version, license and interface behavior are verified. Do not switch to rollback mode as a silent workaround.

## Research evidence

| Source/version | Finding | Evidence class |
|---|---|---|
| SQLite WAL page, accessed 2026-10-08 | Affected range 3.7.0–3.51.2; fixed 3.51.3+, backports 3.44.6/3.50.7; WAL and concurrent write/checkpoint conditions | Documented |
| SQLite 3.51.3 release notes | Release contains WAL-reset fix | Documented |
| CPython 3.12 sqlite3 docs and PCbuild notes | Runtime SQLite is an underlying build dependency; stdlib exposes version | Documented |
| `src/image_correction/correction_jobs.py` lines 439, 526-531, 2965-2967 | Correction store enables and checks WAL | Inspected |
| `tasks/R3_A3_A8_DESIGN_RESEARCH_ASTRA.md` E21 and proposed store changes | A3 requires fixed runtime qualification and reuses SQLite transaction reservation | Inspected |
| `.github/workflows/cpu-ci.yml` | Python minor 3.12; Ubuntu automatic and Windows+Ubuntu manual; patch/runtime SQLite not pinned | Inspected |
| Canonical worktree `.venv` version command | Executed attempt failed because interpreter path is absent; no version produced | Inspected (not_run) |
| PyPI `pysqlite3` 0.6.1; `pysqlite3-binary` 0.5.4.post2 | CPython 3.12 wheel platforms, release metadata and package details as stated above | Documented |

## Validation still required

- Run the requested version probe in the canonical project `.venv`; capture separate actual CI probes on Ubuntu and Windows.
- Verify actual SQLite version and embedded build provenance for any candidate Python distribution or wheel; confirm its license and hashes before an approved dependency change.
- Re-run A3's SQLite contention/order/recovery matrix on Windows and Linux with the exact fixed runtime. CPU primitive success alone does not qualify every production filesystem/deployment.
- No package installation, runtime edit, test, GPU/provider action, secret access, commit or push occurred in this research assignment.
