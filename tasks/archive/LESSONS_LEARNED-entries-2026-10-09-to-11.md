# Lessons Learned: entries 2026-10-09 to 2026-10-11 (archived verbatim 2026-10-11, R3-DOCS-LEAN2)

Moved unchanged from the 'Recent entries' section of [../LESSONS_LEARNED.md](../LESSONS_LEARNED.md); their prevention rules are in its Rules digest.

## Recent entries

### 2026-10-11: live documents grew far past their budgets

- **Symptom:** the user: CLAUDE.md, AGENTS.md and memory must stay lean, why did they grow? Measured: CLAUDE.md 30,664 characters (budget about 30,000), STATUS.md 69,551 (rows up to 1,282 characters, average 466), LESSONS_LEARNED.md 164,772 (1,270 lines, 70 entries; one entry alone 67,275), DECISIONS_INDEX.md 92,727 (82 rows over 300 characters), PM_POLICY.md 23,847 (about 6,300 in superseded modes and review tables).
- **Root cause:** (1) the budgets counted lines, not characters, so one long row passed; (2) LESSONS_LEARNED, PM_POLICY and DECISIONS_INDEX had no budget; (3) agents appended dated narrative to live files and nobody moved closed history to `tasks/archive/`; (4) nothing checked sizes automatically, so the rule in CLAUDE.md section 9 relied on memory.
- **Prevention:** character budgets for every live document and PM memory file in `tools/agent-workflow/doc_budgets.json`, checked by `tools/agent-workflow/hooks/session_context.py` at every PM session start, resume and compaction (decision 263). An edit that would exceed a budget condenses or archives verbatim in the same change set; a live row states the fact once (what, state, link), and history goes to the archive.
- **Evidence:** [R3_DOCS_LEAN_TASK](R3_DOCS_LEAN_TASK.md); archives dated 20261011 in [archive/](archive/).

### 2026-10-11: narrow per-task delta sets let INT drift

- **Symptom:** five waves of INT regressions after R3 merges (stale goldens, profile inventories and required-key tests failing only after the merge).
- **Root cause:** each task ran only its own delta tests; cross-cutting tests (goldens, inventories, required-key and hash-scope tests) were outside every delta set, so they first ran at integration.
- **Prevention:** run the broad delta set listed in the Tests digest before every INT merge, plus the touched modules' tests; run the full suite once at freeze.
- **Evidence:** [R3-DOCS-GEN task](R3_DOCS_GEN_TASK.md); the five INT-FIX waves are in the PM's STATUS record (not re-verified here).

### 2026-10-09: editor tools decode unicode escapes into literals

- **Symptom:** ruff RUF001 on lookalike characters; invisible characters sat in source after a Write/Edit of a test table written as escape sequences.
- **Root cause:** the Write and Edit tools decode a backslash-u sequence in the supplied text, so the file held the literal character, not the escape.
- **Prevention:** build invisible or confusable characters with `chr(code)` (or a tuple of code points) in a Write-tool patch script, then check the file for non-ASCII bytes and CR bytes before running ruff.
- **Evidence:** [R3-AUTO-MODE P3 task](R3_AUTO_MODE_P3_TASK.md), `tests/unit/test_automatic_p3_lifecycle.py`.

### 2026-10-09: synchronous faulthandler and exact test bindings

- **Symptom:** a runner armed a delayed faulthandler timer; PM reported a Windows native crash in another run. A cancellation double patched a separately imported test module, so the intended consumer never ran.
- **Root cause:** treating pytest's timer as safe crash diagnostics and guessing the loaded module name.
- **Prevention:** only `-X faulthandler`/`enable()`; reject positive `faulthandler_timeout` at startup, bound waits locally, record/close the owned process tree. Patch the consumer in `__name__`, verify collected node names, and keep interrupted output out of acceptance counts.
- **Evidence:** [residuals round](R3_INTEGRATION_TASK.md#residuals-round-a1-2026-10-09), real startup-refusal and cancellation regressions.

### 2026-10-09: sparse allowlist properties and fixture lifecycle
- Symptom: three of ten mutants survived a compound randomized allowlist property; the durable integration test initially guessed a tuple helper's interface and skipped the submitted-to-queued transition.
- Root cause: random inputs rarely satisfied all other conjuncts, and test-helper setup was insufficiently inspected.
- Prevention: vary each authorization conjunct while fixing the others true; inspect helper ownership/interfaces and the full state-transition sequence before integration setup. Enter owned fixture cleanup immediately.
- Evidence: [R3 semantic task](R3_SEMANTIC_DEFAULT_TASK.md); three focused survivors rerun after strengthening, all ten killed; durable integration passed with explicit cleanup.

### 2026-10-11: reviewer basetemps escaped the project root; PM used a subagent

- **Symptom:** empty folders `D:\bt-a`, `D:\bt-b`, `D:\bt-c` appeared outside the project (found by the user); the GEN-VERIFY-ESC Opus reviewer ran mutants with `--basetemp="$M/../bt-$1"`, and `..` from its scratch tree resolved to the drive root. Separately the PM ran a research question through the in-session Agent tool instead of a Claude Code CLI worker (decisions 232/233).
- **Root cause:** a relative `..` path in a temp setting, and no check for new paths outside the root before handoff; the PM treated a read-only research question as exempt from the CLI-worker rule.
- **Prevention rule:** every basetemp, TEMP, TMP and scratch path is an absolute path under `<worktree>/.tmp/<task>/`, never built with `..`; agents confirm before handoff that nothing was created outside the project root (footer rule 1). All delegated Claude work, research included, goes through `cli_worker.py` sessions, never the Agent tool.

### 2026-10-11 digest fold (verbatim line moved from the Rules digest)

- Before naming a Codex model in policy or a brief run `codex debug models` and a one-line probe; always pass `--model`; fix a startup failure before relaunching. Every Codex background job needs a live waiter and its job id stored under `.tmp/codex-prompts/*.jobid`; check "completed or only the waiter timed out" before re-arming. A failed Codex session can leave a live GPU step: list project processes and `nvidia-smi` apps and wait for it before relaunching.

- **2026-10-12, Qwen on the dev GPU (decision 280).** Symptom: GPU batch 2 spent about 4 hours requalifying Qwen-Image-2.1 rows on the 8 GB machine although decision 202e limits dev GPU runs to FLUX.2 Klein. Root cause: the PM read "Qwen stays implemented and selectable" as "keep its dev evidence fresh" and copied the runbook row list without checking it against the model-choice decisions. Prevention: before any GPU brief, check every row against the per-machine model decisions (202e, 280) and drop rows for models the user excluded on that machine; report their evidence as stale or unqualified instead.

Digest bullet replaced 2026-10-12 (verbatim):

- Before scheduling a GPU requalification list every queued WP that edits runtime source, check those files against the scope constants and finish all in-scope code changes first; before claiming a stale set hash every touched file at the base commit and search all of `runs/**/*.json` for those hashes (requalify, historical or out of scope). Before merging a fix into a closed release's `main`, run `check_evidence_composition` on every bound profile after the trial merge; if a hash-scoped file changed, hold the fix for the next requalifying batch. After a dependency update re-read every dependent brief's constraints; install a new Git commit with `pip --force-reinstall --no-deps` and read `direct_url.json` back.
