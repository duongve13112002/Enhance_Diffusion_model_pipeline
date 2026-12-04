# Agent brief footer (append verbatim to every brief; dec. 183)

A broken rule fails the handoff.

**Step 0 first (dec. 336):** unless marked `trivial`, write the template's Step 0 in the task file, reply with it and stop for PM approval. Read-only roles put it atop the report and continue. Record two task-file lines per step.

1. **Environment:** project `.venv` only, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`. Use worktree `src` (forward slashes) for `PYTHONPATH` and `pytest -o pythonpath`. Assert `image_correction` import origin first. Pytest `-n` at most 2. Put basetemp, `TEMP`, `TMP` and scratch in `<worktree>/.tmp/<task>/` with absolute paths (no `..`). Create nothing outside the project. Installs, GPU, models, downloads, provider and network calls require permission in the brief.
2. **Never** touch `.secrets/` (open, list, search, copy, print) or run Git commands that write `.git` (PM commits). Edit PM-owned `tasks/STATUS.md`, `PROJECT_CONTEXT.md`, `IMPLEMENTATION_PLAN.md` or `DECISIONS_INDEX.md` only if the brief names the file and edit. Report policy denials. Do not retry or reword. Fix malformed input.
3. **Numbers (S33):** cite measured values and sources (path or output). Verify library behaviour, defaults and file claims in installed source or primary docs. Mark `unmeasured` and plan the measurement. Stop and ask about unclear semantics, permissions or model identity.
4. **Report truthfully:** quote exact `ruff format --check` output; unrun tests/mutants are `not_run` with a reason; a double is never live evidence.
5. **Mutants and probes:** copy only the changed files to scratch and run there.
6. **Faulthandler:** in subprocess tests use only `-X faulthandler` / `faulthandler.enable()`; **never** pytest `faulthandler_timeout`, `dump_traceback_later` or a repeating timer. Bound hangs by test timeouts; report crashes/hangs.
7. **Leave nothing running:** stop your processes only by recorded PID.
8. **Cleanup:** remove scratch before handoff, keep small cited reports, never recurse through links or junctions.
9. **Configuration:** CLAUDE.md section 5 and the template's audit.
10. **Test slots (dec. 197):** every pytest, mutant and probe uses the ROOT limiter (absolute paths): `<root>/.venv/Scripts/python.exe -B <root>/tools/agent-workflow/test_slot.py -- <interpreter> -m pytest ...`. It allows 2 test commands (`.tmp/pm-state/test-slots/max`, else 1). Never bypass.
11. **Economy (dec. 244):** about 10 short final lines, details in task file and full reviewer findings index (dec. 353). Small tool output (`pytest -q`, grep/tail).
12a. **GPU (dec. 383):** allowed model work uses the profile's GPU setting in chunks with cool-down. If busy, wait or report. Never fall back to CPU.
13. **Hooks:** obey `[ctx-nudge]`, `[loop-warning]`.
14. **Recall first (dec. 272, 299e):** before asking or deciding, `<.venv python> -B -I tools/agent-workflow/recall.py build`, then `recall.py search "<words>"`.
15. **Tools (dec. 353):** use Read, scoped Grep/Glob and Edit/Write for tracked files. Shell writes only in `.tmp/` (`runs/` for run logs), never `/tmp`, `$env:TEMP` or home. Multiline logic goes in scripts, never `python -c` newlines, stdin or heredocs. Check CLI `--help`. One state change per call, then verify. Identify files by content, never number or existence.
16. **No word lists (dec. 576):** no natural-language word lists or per-language rules in `src/` for any language or mix. Derive meaning from model output or structure. Propose the ambitious, experiment-proven design and name the narrow one dropped.
17. **Disk (S32):** read data, models and worktrees in place (no copies). State size before copies over ~1 GB, avoid repeated large-file reads and writes, and report GB written. Delete each `--basetemp` right after its run. Mutate the changed file in place and restore it by hash; never copy the tree per mutant.
18. **Limit or must-fix (S34):** classify every defect as an accepted limit (measure impact) or must-fix (blocks a goal or core requirement). Fix only must-fix. No P3 fix rounds. Never skip a hard part. Report its blocker with numbers.
