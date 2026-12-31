# CI stall diagnostics (R3-CI-FIX7)

Purpose: why the Ubuntu shard 4 stall could not be named from run 38840579565, and which installed pytest features the CI now uses to name the next one. Verification status per row.

| Question | Answer | Evidence | Status |
| --- | --- | --- | --- |
| Does pytest 9.1.1 have `faulthandler_exit_on_timeout`? | Yes: `addini(..., type="bool", default=False)`, passed as `exit=` to `faulthandler.dump_traceback_later` in the per-item `pytest_runtest_protocol` wrapper. | `.venv/Lib/site-packages/_pytest/faulthandler.py`; `tests/unit/test_ci_stall_diagnostics.py::test_the_pinned_pytest_has_the_exit_on_timeout_option` | code inspection plus test |
| Does a worker's dump reach the CI log? | On Linux yes: execnet `init_popen_io` redirects fd 2 to the null device only when `os.name == "nt"`, and pytest dups the stderr fd at configure time. | execnet 2.1.2 source | code inspection (Linux run not done) |
| Why did CI-FIX6's `faulthandler_timeout=900` print nothing? | The timer is per test body. A stall between tests, in the controller, in a fixture teardown after the timer, or a frozen runner cannot fire it. | pytest source above; log has no dump and no summary | reasoned |
| Is pytest-timeout needed? | No. Installed features cover the need; it would add a download. | requirements-dev.txt pins | decision, not a measurement |
| Exit-on-timeout value | 600 s: the slowest passing Ubuntu test seen was 353 s. | `--durations` of the passing shards in run 38840579565 | observed |
| Does the shard leak enough to starve 7 GB? | No sign locally: workers grew 835 to 999 MB and 872 to 1135 MB over 8,400 to 9,800 tests, threads 21 to 28, handles 756 to 1472 (Windows). | `memprobe` sampler, Windows, `-n 2` | observed on Windows, not Linux |
| Can the stall be reproduced here? | No: whole shard 4 passes on Windows; the three windows around the `F` and stall points pass (1692 tests). | local runs | observed |

What the CI now prints on Ubuntu: every test id (`-v`), one `[heartbeat]` line per process every 120 s with the running test, its age, process RSS, available memory, free swap and load (`tests/support/ci_heartbeat.py`), a stack dump of every thread and process exit at 600 s inside one test, and a step limit (105 min) below the job limit (120 min). The last id and the last heartbeat of each worker name the stall; a silent heartbeat means the process or the runner froze.

Not proven: the cause of the stall and the two `F` results of run 38840579565 (the `-q` log has no test names). Used by: `.github/workflows/cpu-ci.yml`, [R3_CI_FIX7_TASK](../../tasks/archive/closed-20261231/R3_CI_FIX7_TASK.md).
