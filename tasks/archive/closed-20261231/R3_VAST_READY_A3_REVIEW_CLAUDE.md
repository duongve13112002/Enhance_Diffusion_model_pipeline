> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VAST-READY a3 delta review (Claude Opus 5.5, QA, effort medium, 2026-10-10)

Scope: `git diff e568b2f HEAD` (commit `68f0322`), against `tasks/R3_VAST_READY_A2_REVIEW_CLAUDE.md` F1-F6 and the a3 section of `tasks/R3_VAST_READY_TASK.md`. Sole reviewer (decision 243).

**Verdict: PASS.** No P0-P2. Three P3 notes (non-blocking residuals).

## Findings

| ID | Sev | Where | Class | Steps | Observed vs expected | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| N1 | P3 | `scripts/vast/common.sh:342-344` (`group_alive`), `:355`, `:361`; caller `serve_sglang.sh:126-137` `do_stop` | PID reuse / leader-keyed fallback (pre-existing, not introduced) | `serve_sglang.sh stop` with a stale `.tmp/vast/sglang.pid` whose pid was recycled by an unrelated non-leader process | On Linux `kill -0 -- -pid` fails, the leader fallback `kill -0 pid` succeeds, then `kill -TERM -- -pid` fails and `kill -TERM pid` / `kill -KILL pid` hit the unrelated process. Expected: on a host with process groups, judge and signal the group only. Same behaviour existed before a3 (old `kill -0 pid` and the same TERM/KILL fallbacks), so no regression | Use the single-pid fallback only where group signalling is unsupported (platform adapter), or bind the pid file to `/proc/<pid>/stat` pgid and start time | reasoned |
| N2 | P3 | `tests/unit/test_vast_host_runtime.py` `test_terminate_process_group_kills_a_term_ignoring_member_after_the_leader_exits`, `test_stop_group_by_pid_kills_...` | Test flake risk (Linux only) | `terminate_process_group` / `stop_group_by_pid` return right after `killpg(SIGKILL)` (plus the leader wait); the tests assert `not _pid_alive(member)` at once | The member may still be in state R/S for a few ms before it becomes a zombie, so the assertion can fail on a loaded CI runner. The bash twin sleeps 1 s after KILL and is safe. Production code is fine (`run_plan` then waits through `wait_gpu_free`) | Poll `_pid_alive(member)` for up to about 5 s in both tests | reasoned |
| N3 | P3 | `tasks/R3_VAST_READY_TASK.md` a3 header | Record wording | read | The header says "Claude Sonnet 5.5, effort high"; the brief for this review says attempt 3 ran on Opus 5.5, effort medium. The PM should fix whichever is wrong | Correct the header | read |

Not findings (checked, noted): `_group_exists` counts an unreaped zombie leader as alive, so `_cmd_watch` may report `killed` instead of `terminated` (harmless, bash reaps promptly); a step that exits 0 while leaving a member in its own group is not swept by `run_plan` (pre-existing, outside the delta; serve servers run in their own sessions and are stopped by the script).

## Coverage

| Dimension | Result |
|---|---|
| F1 `--only` ignores unselected deps | Fixed as a class: `gating` filters to selected deps only when `ignore_unselected_dependencies` (`vast_host.py:1856-1863`); `select_steps` keeps profile order, so a selected dependency always runs first and still gates (test `..._unless_the_selection_ignores_them`, mutant X2 killed). Ignored deps printed as `NOTE` and written to `plan-report.json`. Clean |
| F2 three-layer D7 tests | CLI and `run_plan.sh` tests present; author's R1/R2 killed. Clean |
| F3 teardown | Bash `stop_group` and Python `terminate_process_group` / `stop_group_by_pid` now wait on the group and SIGKILL any group still non-empty after the grace, even when the leader exited. Runner grace `2g + interval + 10 s` covers the script's trap sequence (proxy `g+1`, server `g+1`, watcher wait, three `redact-key` helper starts); re-entry of `lc_cleanup` from the TERM trap during the normal stop restarts at most the same two stops, so the bound holds from the runner's SIGTERM. Mutant X3 (one grace) killed. N1 residual |
| F4 stub-runtime lifecycle | The tests run the shipped `serve_sglang.sh run` → `serve_common.sh` → `common.sh` with only the helper interpreter, `sglang` and missing `setsid`/`flock` stubbed (labelled double); `get`/`json-get`/`redact-key` run the real helper. They prove gate order, exit codes, key removal after redaction, TERM → 143 cleanup. Limits: `runtime-record` is stubbed (the real parser is not exercised here), group semantics are shimmed on Windows (author reports `not_run`) |
| `vram_cap=not_run` fail closed | `serve_common.sh:263-267, 282-285`: warn `vram_cap_unverified`, label `qualification=vram_cap_unverified`, exit 3 (`!= ok`); `run_plan` maps exit 3 to `failed exit_code_3`, so dependents are `not_run`. Label key is a valid slug and cannot collide with `SV_LABELS` (no `qualification=` there). Mutant X1 (`= failed`) killed. Clean |
| Config refusals | `cut_order` with a blocking step refused (`vast_host.py:742-747`); runtime port equal to the base profile's VLM port refused, base profile without exactly one explicit port refused (fail closed). Tests present. Clean |
| Regression in changed lines | None found; Windows branch of `terminate_process_group` now also waits after `kill()` (bounded) |
| Linux-only tests | Marked (`needs_posix_groups`, `needs_linux`) and skipped here: 4 `not_run` (2 runtime, 2 lifecycle) plus 1 symlink skip |
| Docs (F5, F6) | N079 statements corrected; `--list --phase` honoured; `MAX_SESSION_MINUTES` named. Clean |
| Security / secrets | Key still read from file, redacted before removal, never on argv in the changed lines. Clean |
| Config audit delta | Rows present for the derived runner grace, both refusals, the named literals; classification plausible. Clean |

## Checks run

- Import origin: `...\.tmp\worktrees\r3-vast-ready\src\image_correction\__init__.py`.
- Slot limiter, `-n 2`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`: `test_vast_host`, `test_vast_host_runtime`, `test_vast_kit`, `test_vast_kit_lifecycle`: **381 passed, 5 skipped** (matches the handoff).
- Mutants (copied allowlist tree under `.tmp/a3-review/`, focused tests, slot limiter): X1 `cap_check != ok` → `= failed`: killed; X2 selected deps also ignored with `--only`: killed; X3 runner grace without the `SCRIPT_STOP_GROUPS` factor: killed.

## not_run

- Ruff, ruff format, mypy: no suspicion (author ran them; PM runs at integration).
- Linux process-group tests (4) and real `setsid`/`flock` group semantics: need Linux (Ubuntu CI).
- Real `runtime-record` on a lifecycle run, `serve_vllm.sh` non-dry-run, anything on a GPU or rented host, the full suite, replay of the author's 14 mutants.

Scratch `.tmp/a3-review/` removed after the run.
