> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Re-Review: PM Workflow Tooling (Attempt 2)

**Reviewer**: Delta Re-Reviewer (Gemini 3.8 Flash High)  
**Scope Analyzed**: Attempt 2 delta in [notes/delta.diff](notes/delta.diff), [notes/R3_WFTOOLS_AUDIT_TASK.md](notes/R3_WFTOOLS_AUDIT_TASK.md), first-round reviews ([R3_WFTOOLS_AUDIT_A1_REVIEW_GEMINI.md](notes/files/R3_WFTOOLS_AUDIT_A1_REVIEW_GEMINI.md), [R3_WFTOOLS_AUDIT_A1_REVIEW_CLAUDE.md](notes/files/R3_WFTOOLS_AUDIT_A1_REVIEW_CLAUDE.md)), and current code copies in `notes/files/`.

---

## 1. Per-Finding Audit Table (F-01..F-08, R-01..R-05)

| ID | Orig Sev | Status | Siblings Swept? | File & Line | Evidence & Verification |
|---|---|---|---|---|---|
| **F-01 / R-04a** | P1 | **Partial** | No (missed parent `<dir>` check) | [`purge_tmp.py:174-186`](notes/files/purge_tmp.py#L174-L186), [`purge_tmp.py:276-303`](notes/files/purge_tmp.py#L276-L303), [`purge_tmp.py:308-336`](notes/files/purge_tmp.py#L308-L336) | `_find_protected` and `_refusal` protect against deleting `.tmp/pm-state` when targeting `.tmp '*'`. However, `_find_protected` only checks `target` and descendants; it never checks if `target` is inside a protected parent. If `purge-older` or `purge-children` is pointed directly at `.tmp/pm-state`, `.tmp/pm-archive`, `.tmp/cli-jobs`, or `.tmp/runs`, `_inside_project` accepts it and all contents inside the protected tree are deleted (*see NF-01*). Busy worker conflict checks (`_busy_conflict`) were properly swept across all 3 entry points. |
| **F-02** | P2 | **Fixed** | Yes | [`cli_worker.py:756-768`](notes/files/cli_worker.py#L756-L768), [`cli_worker.py:784-789`](notes/files/cli_worker.py#L784-L789), [`cli_worker.py:644-650`](notes/files/cli_worker.py#L644-L650) | `retire` checks `live_processes(entry)` and refuses if launcher or worker child still lives; `--force` is restricted only to busy workers with no recorded PID. `start` refuses reusing a retired name if `live_processes(old)` is non-empty. `run_turn`, `update_entry`, and `mark_error` verify session ID matches under `RegistryLock` before mutating. |
| **F-03 / R-01** | P2 | **Fixed** | Yes | [`cli_worker.py:413-434`](notes/files/cli_worker.py#L413-L434), [`cli_worker.py:488-494`](notes/files/cli_worker.py#L488-L494) | `stream_events()` discards non-dict events and catches `(ValueError, RecursionError)`. `assistant_usage()` type-guards `message` and `usage` dicts. `context_of()` traps `(TypeError, ValueError, OverflowError)` and returns `None`. Sibling log readers swept: [`cache_check.py:138-158`](notes/files/cache_check.py#L138-L158), [`usage_breakdown.py:1882-1889`](notes/files/usage_breakdown.py#L1882-L1889), [`workflow_metrics.py:1908-1911`](notes/files/workflow_metrics.py#L1908-L1911), and [`ctx_nudge.py:88-90`](notes/files/ctx_nudge.py#L88-L90). |
| **F-04 / R-02** | P2 | **Fixed** | Yes | [`cli_worker.py:607`](notes/files/cli_worker.py#L607), [`cli_worker.py:455-463`](notes/files/cli_worker.py#L455-L463), [`cli_worker.py:821-825`](notes/files/cli_worker.py#L821-L825) | `run_turn` records `worker_pid: proc.pid` immediately after `Popen`. `live_processes` inspects both `launcher_pid` and `worker_pid` via `as_pid()` and `pid_alive()`. `send` refuses resuming while either process runs. `status` shows `worker=alive/DEAD`. [`pm-supervisor.ps1:79`](notes/files/pm-supervisor.ps1#L79) differentiates orphaned worker processes. |
| **F-05 / R-03** | P2 | **Fixed** | Yes | [`cli_worker.py:198-214`](notes/files/cli_worker.py#L198-L214), [`cli_worker.py:223-253`](notes/files/cli_worker.py#L223-L253), [`cli_worker.py:255-261`](notes/files/cli_worker.py#L255-L261) | Lock file records `<pid> <token>`. `break_stale` inspects owner PID; if `pid_alive(pid)` is true, lock is never broken. Dead owner is broken immediately; ownerless broken only after `STALE_LOCK_SECONDS` (30s). Uses PID-unique graveyard replacement with inode/mtime comparison and `os.link` fallback. `__exit__` verifies `owner[1] == self.token` before unlinking. |
| **F-06** | P3 | **Fixed** | Yes | [`pm-supervisor.ps1:129`](notes/files/pm-supervisor.ps1#L129) | `Get-Content` reads Gemini result JSON with `-Raw -Encoding UTF8` prior to `ConvertFrom-Json`. Tested with non-ASCII UTF-8 fixture. |
| **F-07** | P3 | **Fixed** | Yes | [`precompact_snapshot.py:20`](notes/files/precompact_snapshot.py#L20) | `STATE = Path(os.environ.get("AGENT_WORKFLOW_STATE_DIR") or ROOT / ".tmp" / "pm-state")`. Tested with environment override. |
| **F-08 / R-04b** | P3 | **Partial** | No (missed in `archive_remove`) | [`purge_tmp.py:202-221`](notes/files/purge_tmp.py#L202-L221), [`purge_tmp.py:296-301`](notes/files/purge_tmp.py#L296-L301), [`purge_tmp.py:327`](notes/files/purge_tmp.py#L327) | `_remove_link` uses `os.rmdir` on Windows junctions and checks `not os.path.lexists`. `purge_older` and `purge_children` route through `_remove`. However, [`archive_remove:268`](notes/files/purge_tmp.py#L268) still directly calls `shutil.rmtree(worktree)` instead of `_remove(str(worktree))`, failing to delete junction worktrees (*see NF-02*). |
| **R-04c** | P3 | **Fixed** | Yes | [`purge_tmp.py:55-59`](notes/files/purge_tmp.py#L55-L59), [`purge_tmp.py:230`](notes/files/purge_tmp.py#L230), [`purge_tmp.py:111`](notes/files/purge_tmp.py#L111), [`purge_tmp.py:178`](notes/files/purge_tmp.py#L178) | `_walk()` filters out directory symlinks and Windows reparse points (`FILE_ATTRIBUTE_REPARSE_POINT`). Used across `_archive_reports`, `_size`, and `_find_protected`. |
| **R-04d** | P3 | **Fixed** | Yes | [`README.md:96`](notes/files/README.md#L96) | README updated to describe protected directories, busy worker checks, link removal semantics, and the placeholder `README.md` rule. |
| **R-05** | P3 | **Fixed** | Yes | [`cli_worker.py:427`](notes/files/cli_worker.py#L427), [`ctx_nudge.py:64`](notes/files/ctx_nudge.py#L64), [`session_context.py:618`](notes/files/session_context.py#L618), [`cache_check.py:137`](notes/files/cache_check.py#L137), [`usage_breakdown.py:1878`](notes/files/usage_breakdown.py#L1878), [`workflow_metrics.py:1904`](notes/files/workflow_metrics.py#L1904) | Replaced `splitlines()` with `split("\n")` across all stream-log and note readers to prevent splitting on raw U+2028, U+0085, or form feeds. |

---

## 2. Judgment on the Placeholder Decision

**Implementer Decision**: A nested `.secrets/` or `models/` containing only `README.md` is treated as a checked-out placeholder and does not block worktree removal; entry names are listed, contents are never opened or printed.

**Judgment: ACCEPT (Sound and necessary).**
- **Necessity**: Every worktree in the repository tracks `.secrets/README.md` and `models/README.md`. An unconditional refusal on any directory named `.secrets` or `models` completely breaks worktree purging (`archive-remove` would fail on 100% of standard worktrees).
- **Security Invariants Preserved**: `_is_placeholder` ([`purge_tmp.py:159-168`](notes/files/purge_tmp.py#L159-L168)) enumerates filenames via `os.scandir` without opening or reading file contents under `.secrets/`. If any credential, file, or subdirectory other than `README.md` exists, `_is_placeholder` returns `False`, causing `_find_protected` to refuse deletion.
- **Root Protection Maintained**: Line 176 ([`purge_tmp.py:176`](notes/files/purge_tmp.py#L176)) unconditionally blocks `.secrets` or `models` if targeted directly on the command line; the placeholder exception applies only to nested subdirectories.

---

## 3. Targeted Regression Checks

1. **Purge deleting protected or busy-worker trees through another entry point**:
   - **Vulnerability Found (P1)**: Calling `python purge_tmp.py purge-older .tmp/pm-state 0` deletes all active state ledgers (`cli-workers.json`, `agents.json`, `pm-continuation.md`). Calling `python purge_tmp.py purge-children .tmp/pm-state '*'` deletes `.tmp/pm-state/ctx-nudge`. Calling `purge-children .tmp/cli-jobs '*'` deletes all CLI worker job logs (*see NF-01*).
   - Case variants on Windows (NTFS): `_protected_name` compares exact case strings against lowercase sets (`"pm-state"`, `".secrets"`, etc.). A directory created as `.Secrets` or `Models` or `Runs` is not matched (*see NF-03*).
   - Junctions/symlinks: Target links are not followed, but `archive_remove` fails to delete top-level worktree links (*see NF-02*).
2. **Retire or send allowing two live processes on one session**:
   - **Clean**: `retire` checks `live_processes()` (both launcher PID and worker child PID). `send` checks `live_processes()`, refusing to resume if either launcher or child is alive. `run_turn` records `worker_pid` and validates session ID before saving results.
3. **Lock break while the holder PID lives**:
   - **Clean**: `break_stale` reads owner PID; if `pid_alive(pid)` is true, it exits immediately. Inode and mtime validation with `os.link` prevents TOCTOU clobbering. `__exit__` deletes only its own token.
4. **Malformed log lines crashing status**:
   - **Clean**: `stream_events()` and `assistant_usage()` type-check JSON values and skip non-dicts, `RecursionError`, non-numeric token types, and non-finite numbers.

---

## 4. New Findings

### [NF-01] P1: `purge-older` and `purge-children` targeting a protected directory delete its contents
- **File and Line**: [`purge_tmp.py:174-186`](notes/files/purge_tmp.py#L174-L186), [`purge_tmp.py:276`](notes/files/purge_tmp.py#L276), [`purge_tmp.py:308`](notes/files/purge_tmp.py#L308)
- **Concrete Wrong Result**:
  Running `python purge_tmp.py purge-older .tmp/pm-state 0` deletes `cli-workers.json`, `agents.json`, and `pm-continuation.md`.
  Running `python purge_tmp.py purge-children .tmp/pm-state '*'` deletes `.tmp/pm-state/ctx-nudge` and `.tmp/pm-state/test-slots`.
  Running `python purge_tmp.py purge-children .tmp/cli-jobs '*'` deletes all CLI worker job logs.
  Running `python purge_tmp.py purge-children .tmp/pm-archive '*'` deletes all archived reports.
- **Reasoning**:
  `_inside_project` accepts any directory inside `.tmp`. Neither `purge_children` nor `purge_older` checks whether `parent` is a protected tree or inside one.
  `_refusal(entry)` calls `_find_protected(entry)`:
  ```python
  def _find_protected(target: Path) -> Path | None:
      if _protected_name(str(target.parent), target.name):
          return target
      for root, dirs, _files in _walk(target):
          ...
  ```
  `_find_protected` only inspects `target` and descendants of `target`. It does not check `target.parents`. When `parent` is `.tmp/pm-state`, entry `cli-workers.json` does not match `_protected_name` (`"cli-workers.json"` is not in `PROTECTED_NAMES` and `("pm-state", "cli-workers.json")` is not in `PROTECTED_PAIRS`). `_refusal` returns `None`. `purge_older` calls `_remove`, deleting the file with `os.remove`. This destroys ledgers and evidence, violating Section 6 non-negotiable rules.
- **Minimal Fix**:
  1. In `_find_protected(target: Path)`: check if `target` or any of its parents is protected:
     ```python
     if any(_protected_name(str(p.parent), p.name) for p in (target, *target.parents)):
         return target
     ```
  2. At the start of `purge_children` and `purge_older`:
     ```python
     reason = _refusal(parent, busy)
     if reason:
         raise SystemExit(f"refusing: parent directory {parent} is {reason}")
     ```

---

### [NF-02] P2: `archive_remove` calls `shutil.rmtree` directly, failing on junction worktrees and returning exit 0
- **File and Line**: [`purge_tmp.py:268`](notes/files/purge_tmp.py#L268)
- **Concrete Wrong Result**:
  If a worktree path passed to `archive-remove` is a directory junction or symlink (e.g. `python purge_tmp.py archive-remove .tmp/worktrees/wt_junction`), `shutil.rmtree(worktree)` raises `NotADirectoryError`, which is suppressed by `_on_error`. The link is not deleted, yet `archive_remove` increments no refusal counter, prints `wt_junction: archived 0 reports, left partially...`, and returns 0 (exit 0). If the junction was dangling, `worktree.exists()` evaluates to `False`, falsely reporting `removed`.
- **Reasoning**:
  While `purge_children` ([`purge_tmp.py:296`](notes/files/purge_tmp.py#L296)) and `purge_older` ([`purge_tmp.py:327`](notes/files/purge_tmp.py#L327)) were updated to route through `_remove()` (which handles links with `_remove_link()`), `archive_remove` was overlooked and still calls `shutil.rmtree(worktree, onerror=_on_error)` directly.
- **Minimal Fix**:
  In `archive_remove`, replace `shutil.rmtree` with `_remove`:
  ```python
  removed = _remove(str(worktree))
  state = "removed" if removed else "left partially"
  ```

---

### [NF-03] P3: `_protected_name` is case-sensitive on Windows
- **File and Line**: [`purge_tmp.py:170-171`](notes/files/purge_tmp.py#L170-L171)
- **Concrete Wrong Result**:
  On Windows (case-insensitive NTFS), directories created with mixed casing (e.g. `.Secrets`, `Models`, `Runs`, `PM-STATE`) do not match `PROTECTED_NAMES` and are not protected from deletion.
- **Reasoning**:
  `PROTECTED_NAMES` elements are lowercase strings, but `_protected_name` performs raw string matching `name in PROTECTED_NAMES` without `.lower()`.
- **Minimal Fix**:
  ```python
  def _protected_name(parent: str, name: str) -> bool:
      n = name.lower()
      return n in PROTECTED_NAMES or (os.path.basename(parent).lower(), n) in PROTECTED_PAIRS
  ```

---

## 5. Verdict

**RETURN**
