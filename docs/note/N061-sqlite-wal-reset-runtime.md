# N061: SQLite WAL-reset fix and runtime options

Status: research complete; runtime and cross-platform qualification pending. Created 2026-10-08. No runtime code, tests, dependencies, installs, commits or pushes were changed.

## Question and purpose

Determine whether SQLite's WAL-reset corruption bug applies to the SQLite authority-arbitration design in `tasks/archive/closed-20261231/R3_A3_A8_DESIGN_RESEARCH_ASTRA.md` (E21), identify the project's journal mode and known Python/CI SQLite versions, and compare safe ways to obtain a fixed runtime. The decision affects the A3/A8 implementation's approved SQLite runtime and Windows/Ubuntu qualification.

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

- **Experiment:** The canonical read-only project `.venv` Python 3.12.10 probe reports SQLite 3.49.1 and source ID `2025-02-18 13:38:58 873d4e274b4988d260ba8354a9718324a1c26187a4ab4c1cc0227c03d0f10e70`; it is affected. The worktree has no `.venv` of its own. No package was installed.
- **Inspected:** `.github/workflows/cpu-ci.yml` uses `actions/setup-python` with `python-version: "3.12"`; automatic push/PR matrix is Ubuntu 24.04, while manual dispatch includes Windows latest and Ubuntu 24.04. It does not pin the patch release or SQLite library version. Consequently, exact Ubuntu and Windows CI SQLite versions cannot be established from the workflow alone; capture `sys.version` and `sqlite3.sqlite_version` in each actual CI run.
- **Documented:** CPython's sqlite3 module reports its underlying SQLite library version; it is linked/bundled according to how that interpreter was built. CPython's build notes identify SQLite as an external dependency, so Python's patch number alone is not proof of SQLite's version. [Python sqlite3 docs](https://docs.python.org/3.12/library/sqlite3.html); [CPython Windows build notes](https://github.com/python/cpython/blob/main/PCbuild/readme.txt). **Assumption:** A newer CPython patch might carry a newer SQLite in a given distributor build, but without exact release/build evidence and runtime measurement it cannot be treated as fixed.

### Runtime options (read-only research; none installed)

| Option | Evidence and tradeoff | Assessment |
|---|---|---|
| Newer Python 3.12 patch | Python patch releases do not, by themselves, prove their SQLite build version; system-linked and distributor builds can differ. The workflow's `3.12` selector floats. | Not safe as a standalone fix. Pin a tested interpreter build and assert SQLite >=3.51.3 or an approved fixed backport at startup/qualification. |
| `pysqlite3` wheel | Artifact verification of the requested 0.6.1 wheels could not run: the prescribed `pip download` attempt using the project `.venv` was blocked by the sandbox network (`WinError 10013`). PyPI's accessible listing showed 0.6.0 rather than 0.6.1; do not treat that as proof that 0.6.1 does not exist. Exact wheel hashes, sizes, licenses and embedded SQLite versions therefore remain unknown here. [PyPI pysqlite3](https://pypi.org/project/pysqlite3/). | Not yet a runtime recommendation. Re-run in an authorized artifact-fetch environment; inspect native binaries and import the extracted Windows wheel in isolation before considering adoption. It is a distinct module, not a transparent replacement for stdlib `sqlite3`. |
| `pysqlite3-binary` wheel | PyPI's package page identifies a CPython 3.12 manylinux x86-64 wheel for 0.5.4.post2; no Windows wheel is shown. This research did not obtain and inspect the wheel, so its exact SQLite version and hash/size are not established. The package listing identifies its licensing; verify artifact license files before use. [PyPI pysqlite3-binary](https://pypi.org/project/pysqlite3-binary/0.5.4.post2/). | Does not meet Windows+Linux portability as published. Linux-only candidate remains unqualified until binary inspection. |
| `sqlean`-type package | No particular PyPI package was established here as a supported replacement SQLite runtime with a fixed core library and compatible Windows/Linux CPython 3.12 wheels. SQLite extensions are not necessarily a replacement for Python's linked SQLite core. | Not a qualified option on present evidence. |
| Switch to rollback journal | Avoids the stated WAL-specific defect, but changes current store behavior and must be evaluated against A3's cross-process reservation, locking, reader concurrency and recovery requirements. | Potential source-level workaround; not the smallest safe change without explicit design and process-schedule requalification. |

**Recommendation for PM:** Keep WAL and require a measured fixed SQLite runtime for both supported OSes. No reviewed CPython Windows build evidence establishes a fixed SQLite in either series, and the requested `pysqlite3` 0.6.1 artifacts remain uninspected. On Linux, a runner-image system package version does not establish the SQLite library used by `actions/setup-python`. Therefore no drop-in platform runtime option is approved by this research yet. The next artifact step is to obtain and inspect the exact wheel(s) or qualify a controlled CPython distribution; assert/report the actual SQLite version in CI and deployment. Do not switch to rollback mode as a silent workaround.

## Runtime verification 2026-10-08

Evidence classes are used per row: **documented** for primary-source claims, **inspected** for project/build-source inspection, **experiment** for commands actually run, and **assumption** only for explicit inference. The requested artifact experiment was blocked before download; no SQLite version, wheel hash, size, or wheel license can truthfully be reported for pysqlite3 0.6.1.

| Question / artifact | Finding | Evidence class and source |
|---|---|---|
| `pysqlite3==0.6.1`, CPython 3.12 Windows x86-64 and Linux glibc x86-64 | Unknown. Attempted the requested binary-only pip download with cache and temp redirected below `.tmp/sqlite-verify`; outbound socket access failed with `WinError 10013`, so there were no wheels to extract, inspect, hash, size, license-check, or import. The visible PyPI project listing showed 0.6.0 wheel records; that listing is not evidence about a 0.6.1 artifact. | Experiment (blocked); documented listing [PyPI pysqlite3](https://pypi.org/project/pysqlite3/). |
| `pysqlite3-binary==0.5.4.post2` Linux glibc x86-64 | PyPI documents a CPython 3.12 manylinux wheel and the package licensing; there is no Windows wheel in its published files. Embedded SQLite version, hash and size were not recovered from an artifact. | Documented [PyPI files](https://pypi.org/project/pysqlite3-binary/0.5.4.post2/); artifact experiment not_run (network denied). |
| `actions/setup-python` CPython 3.12 on `ubuntu-latest` | Current runner-image release/readme documents Ubuntu 24.04 and system package `sqlite3` 3.45.1; Ubuntu's package index identifies the noble amd64 package line as 3.45.1-1ubuntu2.8. These do not document whether the selected setup-python CPython uses bundled SQLite or dynamically links this system library, so that linkage and the exact Python runtime SQLite remain unknown. | Documented [runner image release](https://github.com/actions/runner-images/releases), [Ubuntu 24.04 image software](https://github.com/actions/runner-images/blob/main/images/ubuntu/Ubuntu2404-Readme.md), [Ubuntu package listing](https://packages.ubuntu.com/noble/sqlite3). |
| Ubuntu package WAL-reset patch status | Ubuntu sources reviewed here list security fixes for other SQLite CVEs, not this WAL-reset defect; the SQLite upstream bug is not presented as a CVE in the reviewed tracker/notice. Whether Ubuntu has separately patched WAL-reset into its 3.45.1 package is unknown absent a corresponding Ubuntu patch/changelog entry. A 3.45.1 version string alone cannot establish patch status. | Documented [Ubuntu SQLite notices](https://ubuntu.com/security/notices/USN-8775-1), [Ubuntu CVE tracker](https://ubuntu.com/security/cves); patch status unknown. |
| CPython 3.12 Windows installer SQLite | Current CPython 3.12 branch `PCbuild/get_externals.bat` specifies `sqlite-3.49.1.0`, which is below the fixed backport 3.50.7. The source dependency is evidence of the branch build input, not a changelog guarantee for every 3.12.x installer; exact per-installer versions remain unknown from the changelog. | Inspected [CPython 3.12 build input](https://raw.githubusercontent.com/python/cpython/3.12/PCbuild/get_externals.bat); documented [SQLite fix range](https://www.sqlite.org/wal.html#walreset). |
| CPython 3.13 Windows installer SQLite | Current CPython 3.13 branch `PCbuild/get_externals.bat` specifies `sqlite-3.50.4.0`, below the fixed 3.50.7 backport; it is not fixed. This is branch build-input evidence, not a changelog guarantee for every 3.13.x installer; exact per-installer versions remain unknown from the changelog. | Inspected [CPython 3.13 build input](https://raw.githubusercontent.com/python/cpython/3.13/PCbuild/get_externals.bat); documented [SQLite fix range](https://www.sqlite.org/wal.html#walreset). |
| WAL-reset necessary conditions | SQLite states it affects WAL mode with at least two connections to the same file in separate threads/processes, with overlapping write/checkpoint activity. Its detailed sequence requires a completed checkpoint, a second checkpoint starting, and a commit resetting/reusing the WAL during that second checkpoint. SQLite summarizes that the two connections “attempt to write or checkpoint at the same instant.” | Documented [SQLite WAL-reset section](https://www.sqlite.org/wal.html#walreset), especially sections 11 and 11.1. |
| Can a separate arbiter use `DELETE` or `TRUNCATE`? | Those rollback-journal modes avoid this specific WAL-reset bug because they do not use WAL reset. A separate small arbiter database could therefore avoid this defect if it stays out of WAL mode; suitability for locking, cross-process contention, crash recovery and durability is not demonstrated and requires design qualification. | Documented SQLite [journal modes](https://www.sqlite.org/wal.html#activating_and_configuring_wal_mode); suitability is an assumption pending qualification. |
| Can avoiding a concurrent checkpoint suffice? | Merely avoiding an application-initiated overlapping checkpoint is insufficient to prove avoidance: WAL auto-checkpoint is enabled by default and may run on commit at a threshold or last connection close. Disabling all checkpoint activity could avoid the specific race while true, but creates WAL growth/cleanup concerns and is not established here as a safe design. | Documented [automatic checkpoint behavior](https://www.sqlite.org/wal.html#automatic_checkpoint); design conclusion is an assumption. |

The SQLite release-note wording is “Fix the WAL-reset database corruption bug.” [SQLite 3.51.3 release notes](https://www.sqlite.org/releaselog/3_51_3.html). Upstream's WAL documentation explains the more specific concurrent-checkpoint/reset sequence and recommends upgrading to a fixed version; the rollback-mode and checkpoint-avoidance alternatives require A3-specific requalification.

## Research evidence

| Source/version | Finding | Evidence class |
|---|---|---|
| SQLite WAL page, accessed 2026-10-08 | Affected range 3.7.0–3.51.2; fixed 3.51.3+, backports 3.44.6/3.50.7; WAL and concurrent write/checkpoint conditions | Documented |
| SQLite 3.51.3 release notes | Release contains WAL-reset fix | Documented |
| CPython 3.12 sqlite3 docs and PCbuild notes | Runtime SQLite is an underlying build dependency; stdlib exposes version | Documented |
| `src/image_correction/correction_jobs.py` lines 439, 526-531, 2965-2967 | Correction store enables and checks WAL | Inspected |
| `tasks/archive/closed-20261231/R3_A3_A8_DESIGN_RESEARCH_ASTRA.md` E21 and proposed store changes | A3 requires fixed runtime qualification and reuses SQLite transaction reservation | Inspected |
| `.github/workflows/cpu-ci.yml` | Python minor 3.12; Ubuntu automatic and Windows+Ubuntu manual; patch/runtime SQLite not pinned | Inspected |
| Canonical project `.venv` Python 3.12.10 | SQLite 3.49.1, source ID recorded above | Experiment |
| PyPI `pysqlite3` 0.6.1; `pysqlite3-binary` 0.5.4.post2 | Wheel artifact download blocked; published platform metadata is documented, embedded SQLite version not established | Documented / experiment blocked |

## Validation still required

- Capture separate actual CI probes on Ubuntu and Windows; the local canonical project `.venv` probe is complete.
- Verify actual SQLite version and embedded build provenance for any candidate Python distribution or wheel; confirm its license and hashes before an approved dependency change.
- Re-run A3's SQLite contention/order/recovery matrix on Windows and Linux with the exact fixed runtime. CPU primitive success alone does not qualify every production filesystem/deployment.
- No package installation, runtime edit, test, GPU/provider action, secret access, commit or push occurred in this research assignment.
