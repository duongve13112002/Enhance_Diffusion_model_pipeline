> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# TREE-FIX: owned process tree exit authority and wedged-row recovery

R-IDs: R-261 (tooling that runs every worker turn). Kind: code, high-risk (process lifecycle, authorization of exit). Branch `r3-tree-fix` in worktree `.tmp/worktrees/r3-afix-c7`, base `ce590f6c`.

## Problem (PM, 2026-11-21 23:3x, live evidence)

- 2 of the last 3 Claude worker turns on the PM host ended `TreeError: job witness collection failed` after the CLI finished normally (cause `TreeError: incomplete job member snapshot`, `tools/agent-workflow/owned_process_tree.py:293`; traceback in root `.tmp/agy-work/tree-rca/notes/traceback.txt`). Long turns with many short shell/git children fail; a short turn passed.
- Each such row gets `tree_unverified`, which occupies one admission slot forever (`cli_worker.py:808-811`); `send` (`:2594`), `retire --force` (`:2476`) and name reuse (`:2607`) all refuse it and no recovery command exists (residual N-2). Rows `s-nlink` and `s-nlink-rev` are wedged now: 2 of 3 slots.
- Root cause (Gemini pre-mortem `.tmp/tree-premortem.md`, sections 1-2): `wait_members` requires `TotalProcesses == len(members)` (`:339`, `:349`), but Win32 exposes only the active process list, so a child that starts and exits between two snapshots is counted and never witnessed: unreachable by design. Siblings: buffer growth between `active()` and the list query, a listed pid reaped before `OpenProcess`, pid reuse, coalesced notifications.

## PM direction

- Design 1 of the pre-mortem: exit authority = kernel job accounting `ActiveProcesses == 0` read through the still-held job handle (KILL_ON_JOB_CLOSE, no breakaway), plus every retained witness signaled. Witness capture stays as best-effort identity evidence for recorded pids; a missed short-lived child, an un-openable reaped pid or a recycled non-member pid is no longer fatal. A monitor failure that is not one of these documented races stays fatal.
- Fix the buffer race in `capture()` (retry on `ERROR_MORE_DATA` or `count != assigned` with the reported size, bounded; classify the bound).
- New recovery command for a `tree_unverified` row on mechanical evidence only (pre-mortem section 4): launcher and worker recorded identities gone by pid plus creation time, job handle provably closed (unnamed, non-inheritable, never duplicated: show from code), receipt file bound to the row's session; otherwise refuse. Then the row becomes retirable or idle; choose and justify. Update `.agents/ORCHESTRATION.md:318` text only if the command name changes the documented recovery.
- Class sweep: every caller of `wait_members`, `drain`, `finish`, `terminate` and every `tree_unverified` reader (`cli_worker.py`, `agy_backend.py:653`, Codex path); same exit rule for all backends.

## Step 0 (implementer)

Status: Step 0 written 2026-11-21; read-only (Read/Grep/Glob only, no shell, no tests); waiting for PM approval.
`not_run` this turn: `recall.py build/search` (footer 14; needs a shell, which the brief forbids for Step 0), `LESSONS_LEARNED` digest (do it at build start).

### Class sweep (code-inspected, base `ce590f6c`)

| Site | Role | Change under Design 1 |
| --- | --- | --- |
| `owned_process_tree.py:332-350` `WindowsJob.wait_members` | exit rule: `TotalProcesses == len(members)` twice | the defect; new rule below |
| `:273-295` `capture` | buffer race (`count != assigned` raises) | retry sized from the reported `assigned` |
| `:238-260` `retain` | OpenProcess NULL / not-in-job raise | collector path: reaped pid (87) and non-member pid are skipped; leader path (`assign`, `:221`) stays strict |
| `:297-318` `collect` | any capture error becomes `monitor_error` (fatal) | after the change only undocumented failures reach it |
| `:394-405` `drain` | `active()` loop, then `wait_members` | unchanged apart from the rule it calls |
| `:407-413` `terminate` | capture error becomes `monitor_error` | same race classification as `collect` |
| `:470-484` `wait_empty` | agy poll path (`launch_agy_process`, `tree_poll_milliseconds`) | calls `wait_members`, so it gets the same rule |
| `:595-685` `OwnedTree.finish` | sets `tree_unverified`/`tree_owner` on any error | unchanged; gets fewer false errors |
| `:718-819` `run` (native helpers: taskkill, ACL, `--version`) | `terminate` + `drain` | same rule; no change of its own |
| `cli_worker.py:1464-1564` `launch_windows_process` (Claude and Codex, `:1401`) | `finish(cleanup, None, natural)`; `_owned_stop` `:1503` | same rule for both backends |
| `cli_worker.py:1567-1658` `launch_agy_process` | `finish(..., tree_poll_milliseconds, ...)` | same rule (through `wait_empty`) |
| `cli_worker.py:808-818` `require_admission` | `tree_unverified` takes one slot | unchanged; recovery is what frees it |
| `cli_worker.py:2005-2014` `run_agy_turn` | writes/drops `tree_unverified` | unchanged |
| `cli_worker.py:2359`, `:2476`, `:2594`, `:2607` | refuse `send`/`retire`/`retire --force`/name reuse | unchanged; recovery clears the flag first |
| `agy_backend.py:653` `preflight` | refuses `tree_unverified` | unchanged |
| `tests/owned_sleeper.py:32-36`, `test_owned_process_tree_host.py:287`, `test_owned_process_tree_v7.py:106-257` | tests that encode the old rule (`missing` => error; truncated snapshot => error) | inverted/updated as red-before tests; `v7` imports the changed module, so it joins the suites |

Job handle provably closed when the launcher is gone (from the code): `CreateJobObjectW(None, None)` (`:191`), so unnamed and with NULL security attributes, therefore not inheritable (to cite from the MS Learn page in the build turn); there is no `DuplicateHandle` or `OpenJobObject` call in `tools/agent-workflow` (Grep); the handle is held only by the launcher's `WindowsJob`/`PENDING`.

### Unknowns (resolve in the build turn from primary MS docs or a real Win32 test; label each)

1. Does `ActiveProcesses` drop when a process terminates, or only when its last handle closes? Either way the retained witnesses are still awaited. Plan: a real job test.
2. Does `IsProcessInJob` work on an exited process whose handle is still open (a zombie)? If it does not, that pid is classified as reaped rather than foreign. Plan: a real test.
3. Nested jobs (Windows 8+): do the parent job's `ActiveProcesses` count child-job processes, and is breakaway refused without `BREAKAWAY_OK`? Plan: MS Learn "Nested Jobs" and the JOBOBJECT_BASIC_LIMIT_INFORMATION page.
4. Termination order ("Terminating a Process": handles are closed before the process object is signaled). This makes "launcher GONE ⇒ job handle closed ⇒ KILL_ON_JOB_CLOSE fired" sound. Plan: MS Learn.
5. `ERROR_MORE_DATA` (234) semantics of `JobObjectBasicProcessIdList` (whether `NumberOfAssignedProcesses` is filled on failure). Plan: MS Learn plus a double; the retry never trusts it beyond sizing the buffer.

### Questions (ranked; proposed answer = what I build if approved)

1. **State after recovery.** Proposal: *retirable, not idle.* Drop `tree_unverified`, `tree_owner`, `tree_stop_error` and `PROCESS_KEYS`; keep the `error TreeError` status; add `tree_recovered: {at, launcher, worker, receipt}` as audit evidence. Reason: the turn's result was never validated, so resuming its session as `idle` would present an incomplete turn as clean. The PM then runs a normal `retire` and `start`.
2. **Backend scope of `recover-tree`.** Proposal: Claude rows only (the wedged rows `s-nlink`, `s-nlink-rev`). Codex and agy rows are refused with "native recovery unsupported: ACL lease reset path". Reason: their worktree ACL lease and reset authority are a separate high-risk path. The exit rule itself changes for all backends.
3. **Capture retry bound.** Proposal: no new count literal. On `ERROR_MORE_DATA`, or when `count != assigned`, regrow the buffer to `max(assigned, 2*capacity)` and retry. The loop ends at the existing Win32 DWORD buffer-length check (`protocol-bound`, about 29 doublings at most). In the collector, a race that remains after the retry skips that snapshot (non-fatal, because exit authority is the kernel count); a failed query (other than 234) stays fatal.
4. **Which failures are not fatal.** Proposal:
   - Not fatal: `OpenProcess` NULL with last error 87 (reaped); `IsProcessInJob` false (recycled non-member; close the handle and skip). Both apply only to collector/terminate captures.
   - Fatal: `GetProcessId` mismatch, `GetProcessTimes` failure, any other `OpenProcess` error, and every failure on the leader `retain`.
   - Added sanity check (fail closed): `TotalProcesses < len(members)` is impossible.
5. **Recovery evidence set.** Proposal, all checked under `RegistryLock`:
   - the row has `tree_unverified is True` and backend `claude`;
   - `launcher_pid` and `launcher_created` are recorded and their state is `GONE`. `ALIVE`, `UNKNOWN`, a legacy row without created times, or `NO_PID` is refused;
   - the worker state is `GONE` or `NO_PID`; `ALIVE` or `UNKNOWN` is refused;
   - the receipt at `tree_owner` is a regular file (no link) inside the worker's log directory. It has schema `agy-tree-owner/1`, `worker == session_id`, `host_pid == launcher_pid` and `pid == worker_pid` (or null), and its state is not `closed`;
   - the receipt is unlinked after the registry save succeeds.
   Otherwise the command refuses and changes nothing. A missing receipt is refused (proposal: no override flag).

### Plan (TDD; one pytest command at a time through `test_slot.py`)

1. Red tests first (doubles and real Win32, from pre-mortem section 5 items 1-8):
   - short-lived child counted but never witnessed (double: `TotalProcesses > len(members)`, `Active=0`, all signaled ⇒ passes);
   - buffer growth (`ERROR_MORE_DATA` then success ⇒ retained);
   - reaped pid 87 / foreign pid ⇒ skipped; other errors ⇒ fatal;
   - real job: a burst of `cmd /c exit 0` children ⇒ `finish` returns clean.
   Record each red result.
2. `owned_process_tree.py`: the new `wait_members` rule (`monitor_error is None` ∧ `Active == 0` ∧ `Total >= len(members)` ∧ every witness signaled ∧ final `Active == 0`); `capture` regrow; classified `retain(pid, strict)`; docstrings and module text updated.
3. `cli_worker.py recover-tree <name>`: the Q5 checks, the Q1 state, the parser entry and help text; refusal tests (launcher alive, unknown, legacy, receipt mismatch/link/missing, native backend) and a success test with dead recorded identities (doubles for `process_state`).
4. Docs at acceptance: `ORCHESTRATION.md:318` names `recover-tree` as the recovery for `tree_unverified`; the residual N-2 note; `docs/note` research entry (MS citations).
5. Checks: targeted suites (brief, plus `v7`, `host`, `native`); 3-10 mutants on the changed lines (a scratch copy); `ruff check`, `ruff format --check`, mypy once; Research evidence, Configuration audit and literal classes filled; scratch removed.

**Finish line (checkable):** the old-rule tests fail before and pass after; the real Win32 burst test passes with `TotalProcesses > witnessed`; `recover-tree` refuses in each of the Q5 negative cases and frees the slot (admission count drops by one) only in the positive case; 3-10 mutants killed; ruff, format and mypy are clean; the audit tables are filled.

**Configuration impact (draft):** no new user or deployment value. The cleanup timeout and poll values stay as they are in the profile. The retry bound is the Win32 buffer limit (`protocol-bound`); 87 and 234 are Win32 wire codes (`protocol-bound`). `recover-tree` takes only the row name.

## PM approval and build (2026-11-21 23:3x-23:5x)

- PM approved all 5 proposed answers as written. The o-tree Step 0 turn itself ended TreeError, so all 3 admission slots were wedged and no worker could be admitted: the PM built the change itself (decision 621 spirit, worker-interaction defect; PM decision pending user review, `tasks/STATUS.md`). Reviews: Gemini (diff), then a fresh Sonnet after install, when `recover-tree` has freed the slots.
- **Changes:** `owned_process_tree.py`: `ERROR_INVALID_PARAMETER`/`ERROR_MORE_DATA`; `retain(pid, leader=)` skips a reaped (87) or non-member snapshot pid, leader strict; `capture` regrows only on kernel evidence (`ERROR_MORE_DATA`, or more assigned than the buffer) geometrically, other failures fatal; `wait_members`: `ActiveProcesses == 0` and `TotalProcesses >= witnesses`, every witness signaled, final `ActiveProcesses == 0` and `TotalProcesses` unchanged. `cli_worker.py`: `recover_tree()` + `recover-tree --name` (Q1 retirable, Q2 Claude only, Q5 evidence set; `TREE_RECEIPT_SCHEMA`, `RECOVERABLE_RECEIPT_STATES`). Tests: new `test_owned_process_tree_v9.py` (26), v7 property and membership test updated, one lambda signature in `test_owned_process_tree.py`. Docs: `.agents/ORCHESTRATION.md:318`.
- **Red/green:** HEAD module (tagged stash of the one file): 12 failed in v9+v7; real Win32 concurrent burst (`start /b`, 40 children) failed 1 of 3 runs on HEAD ("still has members at exit deadline" from the monitor error), the live symptom; fix: 5 of 5 pass. Note: a serial burst passed on HEAD too, so the real test uses concurrent children.
- **Suites:** the 33 test files importing `owned_process_tree` or `cli_worker`: 2486 passed, 2 skipped. ruff check and format clean; mypy on both modules clean.
- **Mutants (5, all killed):** M1 exit rule `<` -> `!=` (v9 unwitnessed test); M2 reaped pid skipped for the leader (v9 reaped test); M3 `ERROR_MORE_DATA` ignored (v9 regrow test); M4 recover accepts an unknown launcher (v9 refusal `launcher=unknown`); M5 final total check dropped (v9 member-added test).

## v2 (2026-11-22, PM): partial snapshot after install

- **Live symptom:** the installed fix still ended the s-tree-rev review turn with "incomplete job member snapshot" (`owned_process_tree.py:322`, via collector, then "job witness collection failed").
- **Host experiment:** `.tmp/pm-state/archive/tree-probe-20261122/probe_snapshot.py` (archived copy; it ran from `.tmp/tree-probe/`; Git Bash fork burst) recorded a successful list `(ok, error 0, assigned 10, count 9, capacity 51)`: a member counted but not listable although the buffer fit. v1 treated count < assigned as fatal.
- **Fix:** `capture` accepts `ok and count <= assigned <= capacity` and retains the listed ids (exit still decided by job accounting); count > assigned stays fatal (v7 truncated test now uses assigned 1, count 2). Sonnet P3s applied: #1 `docs/note/R3-agy-parity.md` exit rule, #2 `tools/agent-workflow/README.md` names `recover-tree`, #3 receipt `platform` must equal `sys.platform` (process probes are host-local), #7 receipt unlink failure only warns (row already released). P3 #4-6, #8 kept as residuals.
- **Tests:** v9 +3 (partial snapshot, `platform` refusal, unlink failure), v7/v9/tree/host: 163 passed; ruff, format, mypy clean. Mutants (4, all killed): break `<=` -> `==` (partial test); `<= capacity` dropped (truncated regrow test); platform check dropped (refusal `platform`); `except OSError` -> `ValueError` (unlink test).
- **Host red/green:** `.tmp/pm-state/archive/tree-probe-20261122/probe_v2.py <module dir> 20` (real `WindowsJob`, Git Bash 40-fork burst, assign/resume/drain), 20 runs each: installed v1 7 of 20 "job witness collection failed" from "incomplete job member snapshot"; v2 0 of 20.
- **Live check pending:** a long Claude worker turn must end without `tree_unverified`.

### Research evidence

| Question | Answer | Source | Kind |
|---|---|---|---|
| Does the active list include exited members? | No: `JOBOBJECT_BASIC_PROCESS_ID_LIST` lists active processes; `TotalProcesses` counts all since creation including terminated | MS Learn JOBOBJECT_BASIC_ACCOUNTING_INFORMATION / _PROCESS_ID_LIST (via Gemini pre-mortem `.tmp/tree-premortem.md` s1) | documented (secondary) |
| Buffer too small | `QueryInformationJobObject` fails with `ERROR_MORE_DATA` | same | documented (secondary) |
| Reaped pid | `OpenProcess` returns NULL, last error 87 | MS Learn OpenProcess (pre-mortem s1) | documented (secondary) + v9 double |
| Job handle closable by anyone else | No: `CreateJobObjectW(None, None)` unnamed, NULL attributes (not inheritable); no `DuplicateHandle`/`OpenJobObject` in `tools/agent-workflow` | code inspection (o-tree Step 0, grep) | code |
| Live race reproduces on the host | Yes, 1 of 3 concurrent-burst runs on HEAD | v9 real test | experiment |
| Can a successful list be shorter than `assigned`? | Yes: `(True, 0, 10, 9, 51)` under a Git Bash fork burst | `.tmp/pm-state/archive/tree-probe-20261122/probe_snapshot.py` | experiment |
| Step 0 unknowns 1-3 (ActiveProcesses drop timing, IsProcessInJob on zombies, nested jobs) | not resolved from primary docs; design does not depend on 1-2 (witnesses still awaited; non-member is skipped), 3: nested jobs count in the parent job | not_run (primary-doc read), PM | assumption, labelled |

### Configuration audit

| Item | Value | Class | Test |
|---|---|---|---|
| `ERROR_INVALID_PARAMETER` 87, `ERROR_MORE_DATA` 234 | Win32 wire codes | protocol-bound | v9 reaped / regrow |
| regrow factor 2 and the existing DWORD buffer bound | convergence bound, no count limit | protocol-bound | v9 truncated / v7 buffer length |
| `TREE_RECEIPT_SCHEMA` | `agy-tree-owner/1` from `OwnedTree.record` | artifact-bound | v9 refusal `schema` |
| `RECOVERABLE_RECEIPT_STATES` | states `record()` writes before `closed` | artifact-bound | v9 refusal `state=closed` |
| backend `claude` only for `recover-tree` | native rows hold an ACL lease (Q2) | safety-bound | v9 refusal `backend` |
| receipt `platform` == `sys.platform` | host-local process probes | safety-bound | v9 refusal `platform` |
| No new user/deployment value | timeouts and poll stay profile values | n/a | existing suites |

`not_run`: Windows manual CI dispatch (with the nlink fix); Ubuntu CI on push; primary-doc reads of the three Step 0 unknowns.
