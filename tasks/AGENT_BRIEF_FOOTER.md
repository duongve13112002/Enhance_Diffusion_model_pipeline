# Agent brief footer (append verbatim to every brief; decision 183)

Breaking a rule fails the handoff.

**Step 0 first (dec. 336):** unless the brief marks the task `trivial`, write the template's Step 0 in your task file, reply with it and stop for PM approval; read-only roles put it atop their report and continue. Then build step by step, two lines per step in the task file.

1. **Environment:** project `.venv` only; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` and `pytest -o pythonpath` = worktree `src` (forward slashes); assert `image_correction` import origin first; pytest `-n` at most 2; basetemp, `TEMP`, `TMP`, scratch: absolute paths under `<worktree>/.tmp/<task>/` (no `..`); create nothing outside the project. No installs, GPU, model loading, downloads, provider or network calls unless the brief allows.
2. **Never** touch `.secrets/` (open, list, search, copy, print); run Git commands that write `.git` (the PM commits); or edit PM-owned `tasks/STATUS.md`, `PROJECT_CONTEXT.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS_INDEX.md`, unless the brief names the file and the edit.
3. **No assumptions.** Verify library behaviour, defaults and file claims against installed source or a primary document, cite it, label the rest assumptions. Ambiguous semantics, permissions or model identity: stop, ask.
4. **Report truthfully:** quote exact `ruff format --check` output; list unrun tests/mutants as `not_run` with a reason; a double is never live evidence.
5. **Mutants and probes** run on a scratch copy, never in place; copy only `src`, `tests`, `prompts`, `configs`, `contracts`, `scripts`, `tasks`; never the whole worktree (it reached `.secrets`).
6. **Faulthandler:** in subprocess/multi-process tests use only `-X faulthandler` / `faulthandler.enable()`. **Never** use pytest `faulthandler_timeout`, `faulthandler.dump_traceback_later` or any repeating faulthandler timer (Windows CPython 3.12.10 access violations). Bound hangs with test timeouts; diagnose and report a crash or hang, never retry it away.
7. **Leave nothing running:** stop every server, worker, runner and background command you started.
8. **Clean up** scratch before handoff, keeping small cited reports; never recurse through links/junctions.
9. **Configuration:** CLAUDE.md section 5 and the template's audit.
10. **Test slots (dec. 197):** run every pytest, mutant or probe command through the limiter (absolute paths): `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B D:/Project_github/Enhance_Diffusion_model_pipeline/tools/agent-workflow/test_slot.py -- <interpreter> -m pytest ...`. It allows 4 test commands at once (2 in a GPU job); never bypass it.
11. **Economy (dec. 244):** final reply at most about 10 short lines (result, checks, open questions; details in task file); small tool output (`pytest -q`, grep/tail, needed ranges, no whole files or diffs).
12. **Process safety:** stop only processes you started, by recorded PID, never by name or command line.
13. **Hooks:** do what `[ctx-nudge]` and `[loop-warning]` say.
14. **Recall first (dec. 272, 299e):** before asking or deciding, `<.venv python> -B -I tools/agent-workflow/recall.py build`, then `recall.py search "<words>"`; never re-ask a settled point.

One-line Gemini form (no double quotes):

Rules: work and read only inside your workspace; no subagents, file explorers or web, URL or network tools; read the exact files the task names; an implementation job first writes its unknowns, at most 5 ranked questions and a short plan with a finish check, then stops until approved; other jobs finish in this session; never read or mention .secrets; run no commands unless told; do not assume - cite the file or primary source for every claim, label the unverified as assumption; if ambiguous, write the question, do not guess; report truthfully, listing what you could not check; keep the final reply short; leave nothing running.
