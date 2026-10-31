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
