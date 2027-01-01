# Agent brief footer (append verbatim to every brief; dec. 183)

A broken rule fails the handoff.

**Step 0 (dec. 336, 878):** large task (new feature, architecture, contract): write template Step 0, reply, stop for PM approval; else short plan with finish line in task file, continue. Read-only continues. Two task-file lines per step. `Kind: short` (1230): no tables; runtime path needed = stop, report.

1. **Environment:** project `.venv` only, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`. Use worktree `src` (forward slashes) for `PYTHONPATH` and `pytest -o pythonpath`. Assert `image_correction` import origin first. Pytest `-n` at most 2. Put basetemp, `TEMP`, `TMP` and scratch in `<worktree>/.tmp/<task>/` (absolute, no `..`). Create nothing outside the project. Installs, GPU, models, downloads, provider and network calls need brief permission.
2. **Never** touch `.secrets/` (open, list, search, copy, print) or run Git commands that write `.git` (PM commits). Edit PM-owned `tasks/STATUS.md`, `PROJECT_CONTEXT.md`, `IMPLEMENTATION_PLAN.md` or `DECISIONS_INDEX.md` only if the brief names file and edit. Report policy denials. Do not retry or reword. Fix malformed input.
3. **Numbers (S33):** cite measured values with source (path or output). Verify library behaviour, defaults and file claims in installed source or primary docs. Mark `unmeasured` and plan the measurement. Stop and ask about unclear semantics, permissions or model identity.
4. **Report truthfully:** quote exact `ruff format --check` output; unrun tests/mutants are `not_run` with a reason; a double is never live evidence.
5. **Mutants and probes:** copy only the changed files to scratch and run there.
6. **Faulthandler:** in subprocess tests use only `-X faulthandler` / `faulthandler.enable()`; **never** pytest `faulthandler_timeout`, `dump_traceback_later` or a repeating timer. Bound hangs by test timeouts; report crashes/hangs.
7. **Leave nothing running:** stop yours only by recorded PID.
8. **Cleanup:** remove scratch before handoff, keep small cited reports, never recurse through links/junctions.
9. **Configuration:** AGENTS.md section 5 and the template's audit.
10. **Test slots (dec. 197):** every pytest, mutant and probe uses the ROOT limiter (absolute paths): `<root>/.venv/Scripts/python.exe -B <root>/tools/agent-workflow/test_slot.py -- <interpreter> -m pytest ...`. It allows 2 test commands (`.tmp/pm-state/test-slots/max`, else 1). Never bypass.
11. **Economy (dec. 244):** ~10 final lines, details in task file and full reviewer findings index (dec. 353). Small tool output (`-q`, tail).
12a. **GPU (dec. 383):** allowed model work uses the profile's GPU setting in chunks with cool-down. If busy, wait or report; never fall back to CPU.
13. **Hooks:** obey `[ctx-nudge]`, `[loop-warning]`.
14. **Recall first (dec. 272, 299e):** before asking or deciding, `<.venv python> -B -I tools/agent-workflow/recall.py build`, then `recall.py search "<words>"`.
15. **Tools (dec. 353):** use Read, scoped Grep/Glob and Edit/Write for tracked files. Shell writes only in `.tmp/` (`runs/` for run logs), never `/tmp`, `$env:TEMP` or home. Multiline logic goes in scripts, never `python -c` newlines, stdin or heredocs. Check CLI `--help`. One state change per call, then verify. Identify files by content, never number or existence.
16. **No word lists (dec. 576):** no natural-language word lists or per-language rules in `src/` for any language or mix. Derive meaning from model output or structure. Propose the ambitious, experiment-proven design and name the narrow one dropped.
17. **Disk (S32):** use data, models and worktrees in place; size first above ~1 GB; report GB written. Delete each `--basetemp` after use. Mutate in place, restore by hash.
18. **Limit or must-fix (S34):** classify every defect as accepted limit (measure impact) or must-fix (blocks a goal or core requirement). Fix only must-fix; no P3 fix rounds. Never skip a hard part. Report its blocker with numbers.
