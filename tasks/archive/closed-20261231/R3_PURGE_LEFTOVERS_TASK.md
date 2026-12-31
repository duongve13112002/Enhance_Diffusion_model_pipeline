> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3_PURGE_LEFTOVERS: retire --purge-transcript also removes a worker's leftover transcript folders

Decisions 501 (purge on retire), 109 (delete temp promptly). User 2026-10-31: "khi agent nào ko đụng đến thì xóa nha" (delete an agent's transcript as soon as it is unused); ~/.claude reached ~10 GB.

## Problem (PM evidence)
`tools/agent-workflow/cli_worker.py:976 purge_transcript` deletes only `<projects>/<cwd-slug>/<session_id>.jsonl`. Claude Code also keeps `<projects>/<cwd-slug>/<session_id>/` (tool-results, subagents), and the `<cwd-slug>` folder of a worktree stays after its last session is gone. 190 such folders (1.55 GB) piled up for removed worktrees.

## Scope
1. `purge_transcript` also removes the `<session_id>/` directory beside the `.jsonl` (same canonical-UUID rule; never follow a link or junction; refuse anything not directly inside one project folder of `projects`).
2. After that, remove the `<cwd-slug>` folder when it is empty, except the main project folder of this repository (the PM session lives there) and never `memory/`; a non-empty folder stays.
3. Return value / CLI output lists every removed path. Tests in `tools/agent-workflow/tests/test_cli_worker.py` for: jsonl + dir removed; slug folder removed when empty; slug folder kept when another session remains; main project folder kept even when empty of sessions; link/junction never followed; non-canonical id refused (existing test kept).

## Result (Step 0: none, PM-specified)
- Changed `cli_worker.py` (`purge_transcript`, new helpers `is_link`, `remove_tree_no_follow`, `project_slug`, `protected_project_slugs`) and `tests/test_cli_worker.py` (4 new tests; the old test no longer keeps `<sid>/`).
- Main-folder protection: slug of `ROOT` plus, for a `.tmp/worktrees/<x>` ROOT, the main repo root; `memory` never removed.
- Tests (via test_slot, `-n 2`): `test_cli_worker.py` + `test_cli_worker_live.py` 136 passed. Ruff format/check clean, mypy `cli_worker.py` clean.
- Mutants (4, scratch copy): empty-check `before` guard, protected-slug guard, nested-link branch, session-dir link guard; first run 1 survived (unrelated empty folder), test added, all 4 killed.
- Link test uses symlink, else `mklink /J` junction (symlinks unavailable here, junction path ran).
- Configuration audit: no new configurable value; slug rule is a Claude Code wire convention (`protocol-bound`).

## Out of scope
No deletion of other sessions, no bulk cleanup command, no change outside `tools/agent-workflow/`.

## Review R1 (single pass, decision 112; revision `3ed1ecc4`)
Verdict: **no P0-P2**. Three P3 (non-blocking). Checks: focused tests `test_cli_worker.py -k purge_transcript` plus 12 own probes (tmp dirs under `.tmp/r3-purge-review`, real `~/.claude` untouched), 3 mutants. Windows only (junctions run; symlinks and Ubuntu `not_run`, only reasoned: `is_symlink` branch unlinks, `os.path.isjunction` exists on 3.12 and returns False on POSIX, `requires-python >=3.12`).

| # | Sev | Where | Finding |
|---|---|---|---|
| 1 | P3 | `cli_worker.py:1030-1048` | Partial failure loses the report. Probe: a read-only file in `<sid>/sub` (`os.chmod S_IREAD`, Windows) or a patched `Path.unlink` raising PermissionError: `purge_transcript` raises, the `.jsonl` is already gone, `<sid>/` is half-removed and the CLI prints a traceback instead of the deleted list (`retire` saved `retired` first, `cli_worker.py:1490`). No wrong deletion; a retry removes the rest (probe: retry removed 3, folder gone). Fix: catch OSError per child, keep going, report removed plus failed paths (or `onexc` that clears read-only). |
| 2 | P3 | `tests` | Two guards survive mutation: top-level link filter `not is_link(p)` (`cli_worker.py:1031`, m1; equivalent to the `resolve().parent != base` guard except for an in-base alias link, where the same session is deleted anyway, probe `to_sibling`) and `folder.name != "memory"` (m3). The latter is dead for the real layout (`memory/` lives inside the slug folder, so the folder is non-empty and stays; probe `memory_inside_slug` passes) and the test puts `memory` at the `projects/` level. Fix: add a test with `<slug>/memory/m.md`, optionally drop the dead guard. |
| 3 | P3 | `cli_worker.py:1447` | `--purge-transcript` help text still says only "<session_id>.jsonl"; `.agents/ORCHESTRATION.md:308` the same. Fix: mention the `<session_id>/` directory and the emptied project folder. |

Coverage (all clean unless listed): path escape / outside base (junction slug folder to outside, base itself a junction: no escape, `resolve().parent == base` plus link filter); link followed at slug, session dir (junction in place of `<sid>`: kept, target intact), nested junction (dropped, target `d/k` intact); non-canonical or mixed-case id (existing parametrized test, `uuid` round-trip, `SID.upper()` refused); other sessions' files (only `<sid>.jsonl` and `<sid>/` touched; stranger file or dir in the folder keeps it); main folder protection (`project_slug` of `D:\Project_github\Enhance_Diffusion_model_pipeline` = `D--Project-github-Enhance-Diffusion-model-pipeline`, of this worktree = the real folder name `...--tmp-worktrees-r3-purge-leftovers`, equal to the scratchpad folder name Claude Code produced; worktree ROOT adds the main slug; a lower-case drive-letter folder is protected via `.lower()`, m2 killed by the existing test; a worktree outside `.tmp/worktrees` protects only its own slug and a folder is removed only when this call emptied it, so harm is bounded to an empty folder); folder removal only when `len(removed) > before` and empty (non-empty with `memory/` or a stranger stays); partial failure: finding 1; Windows/Linux: junction removal uses `rmdir` (target stays, probe), file symlink or dir symlink uses `unlink`; mutants: m1 survived, m2 killed, m3 survived.

Probe note: file `.tmp/r3-purge-review/` was deleted after the run (links dropped first, never recursed through).

## Fix P3

Step 0: none, PM-specified. Configuration impact: None (workflow tooling only). R-136 (decisions 109, 501).

- Finding 1: `cli_worker.remove_entry` / `remove_tree_no_follow` collect `OSError`s in a `failed` list and go on (no ACL or read-only change; a dir with a failed child is kept); `purge_transcript(..., failed=)` returns removed paths as before; `retire --purge-transcript` prints `deleted ...` and `NOT removed ...` lines and returns 1 when anything failed (worker stays retired).
- Finding 2: tests `..._keeps_a_slug_folder_that_still_has_memory`, `..._never_enters_a_linked_project_folder`, `..._never_removes_a_top_level_memory_folder`. The `folder.name != "memory"` guard is NOT dead (the mutant removing it was killed: a transcript in `projects/memory/` empties that folder), so it stays.
- Finding 3 tests: `..._continues_past_a_failed_entry_and_reports_it` (patched `Path.unlink`) and `test_retire_purge_transcript_exits_non_zero_listing_both_kinds` (CLI exit 1).
- Checks (once): test_slot.py + `-n 2` over test_cli_worker, _live, _identity, test_guard_settings, test_ctx_nudge, test_hook_robustness, test_pm_invariants, test_pm_supervisor, test_brief_lint, test_clean_checkout: 538 passed. `ruff check tools/agent-workflow`: All checks passed; `ruff format --check` on the 2 changed files: "2 files already formatted"; mypy cli_worker.py: no issues.
- Mutants (scratch copy, `-k "purge or retire"`): m0 `except OSError` -> other: killed; m1 drop `clean and`: killed; m2 `return 1` -> `return 0`: killed; m3 drop memory guard: killed; m4 drop the unchanged `folder.resolve().parent != base` check: survived (redundant with glob + link filter; untouched).
- Scratch `.tmp/purge-p3/` deleted.
