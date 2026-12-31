> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PRECFIX a1 review (Claude Opus 5.5, effort high, first pass)

Scope: `git diff 058def8 9d30e40` (editor_smoke, flux2_smoke, resources, new test file) and handoff `tasks/R3_PRECFIX_TASK.md`. Single-pass review (decision 112).

## Verdict: PASS

No P0-P2 finding. Two P3 findings and three notes are non-blocking.

## Findings

| ID | Sev | file:line | Bug class | Sibling sweep | Probe | Observed vs expected | Minimal fix | Status |
|---|---|---|---|---|---|---|---|---|
| F1 | P3 | `src/image_correction/editor_smoke.py:428`, `:467`, `:457` | Identity and binding: Popen PID used as the interpreter PID (same class as the fixed defect, in unchanged lines) | All `_process_rss_bytes(<popen pid>)` uses in the two runners. FLUX already samples tree RSS (`_process_tree_rss_bytes(owned_process_ids)`, `flux2_smoke.py:480`). FLUX `reaped` (`flux2_smoke.py:519`) also checks the launcher PID only, but the job close kills the tree, so it is evidence-only. | Real Windows probe (below): Popen PID 45524 is the launcher, and the interpreter 59164 has ppid 45524. | On Windows the SDXL `child_peak_rss_bytes` is the launcher's RSS, not the model process's RSS, and `rss_after` checks only the launcher. Expected: tree RSS, as in FLUX. No gate reads the field, so there is no false pass, only misleading evidence. | Sample `_process_tree_rss_bytes(ids)` from the ids already polled per iteration, and record tree reaping. | reasoned (code path) plus probe of the PID split |
| F2 | P3 | `tests/unit/test_precision_owner_tree.py:174` | Type confusion (bool is int) | Checked `resources.py:473-474`. `validate_precision_owner` (`resources.py:453`) already rejects bool before the tree check in both runners, so this is defence in depth only. | Reviewer mutant R1: `type(process_id) is int` -> `isinstance(process_id, int)` | SURVIVED (22 passed). Case `(True, False)` uses the set `{100, 200}`, where `True` never collides. Expected a kill. | Add the case `precision_owner_in_tree({"process_id": True}, {1})` and expect `False`. | reproduced |

Notes (non-blocking):
- N1, binding breadth. The accepted set is every PID observed in the tree, not only the interpreter the launcher spawned. On Linux the venv interpreter execs directly, so before this change the binding was exact. Now a same-group helper process would also satisfy it. No wrong result is reachable from the child's own code path: `torch_precision_ownership` asserts `owner.process_id == os.getpid()` (`resources.py:481`), and reports are exclusive-create (`xb`, `flux2_smoke.py:1357`, `editor_smoke.py:1401`). Optional tightening: on Linux require the Popen PID; on Windows record and require a parent-PID chain to the launcher.
- N2, PID reuse. An observed member that exits early could have its PID reused by an unrelated process during the run. That process would also have to write the run's exclusive-create report before the child does, and the child would then fail on `xb` and exit non-zero. Not reachable without a hostile same-user writer, which is out of the threat model.
- N3, evidence. Neither report records the observed PID set or which member owned precision. Adding them would make a later audit self-contained.

## Coverage

| Dimension | Result | Evidence |
|---|---|---|
| Correctness of the allowlist invariant | clean | `resources.py:465-474`: exact `int`, set membership. Both runners seed the set with the Popen PID and add the polled job or group IDs every iteration, before `poll()` can end the loop. |
| Windows job membership semantics | clean | `WindowsJob` is anonymous, its handle is not inherited (`PROC_THREAD_ATTRIBUTE_HANDLE_LIST` lists only std handles, `sam3_process_ownership.py:881-890`), and it is assigned at creation via `JOB_LIST`. `process_ids` fails closed on overflow or bad counts (`:317-336`). Live probe: the interpreter PID was in the job; the parent PID was not; a `CREATE_BREAKAWAY_FROM_JOB` grandchild (18356) stayed in the job; the job was empty after exit. |
| Linux `linux_process_group_ids` | clean | Fields `[2]`/`[3]` after the last `)` are pgrp and session (`:124-126`), and membership needs both equal to the leader. A `setsid` escapee is never observed, so it is refused (fail closed). A foreign process cannot hold pgid or sid equal to the leader: Linux does not recycle a PID while it names a live group or session (kernel `struct pid` refcount; reasoned, not probed here: no Linux host). Swallowed `OSError` falls back to `{leader}`, which shrinks the set, never widens it. |
| Short-lived child before first poll | clean (fail closed) | Only the Popen PID is accepted. On Windows the interpreter would then be refused, which is a false refusal, not a false pass. Covered by `test_child_exiting_before_first_poll_binds_only_the_popen_pid`. A real qualification child runs far longer than the 0.2 s poll. |
| Type confusion | clean in code; test gap F2 | `type(...) is int` rejects bool, float and str; `validate_precision_owner` runs first. |
| New per-poll call in editor_smoke: failure and leak paths | clean | `ProcessOwnershipError` is raised inside `try`, `finally: self.close()` reaps, and the caller (`editor_smoke.py:601-623`) catches `BaseException`, writes the failure report and wraps it in `EditorLiveSmokeError`. Bounded at 4096 IDs. No new handle: `process_ids` allocates a ctypes buffer only. |
| Sibling sweep (same bug class) | F1 only | `git grep` on 058def8 found exactly two `process_id != <popen pid>` sites, both fixed; none remain at 9d30e40. Service PID checks already use owned-tree membership: `flux2_private_http.py:1069,1097` (`_owned_ids`), `qwen21_qualification.py:2880-2886`, `images_edit_qualification.py:2278-2283`. The sam3, embedding (`embedding_server.py:357`, `qwen_embedding_backend.py:353`, `embedding_gemma2_backend.py:453`) and editor service markers only call `validate_precision_owner`, with no Popen comparison. The `os.getpid()` comparisons in `admitted_threads`, `correction_jobs`, `auto_reference_access` and `reviewed_authorizations` are in-process fork guards, not this class. `b3_cluster_smoke.py:2497` compares a registry tuple to the same `Popen` object. |
| Security and secrets | clean | No secret path is touched. Error texts carry no PIDs. |
| Configuration audit | clean | No setting is added. The membership rule is `safety-bound` and the error text is `protocol-bound`, which agrees with the handoff. |
| Lifecycle and cleanup | clean | Cleanup ordering is unchanged in both runners. |
| Tests | adequate; F2 gap | 22 tests cover both runners, both platform branches, launcher acceptance, foreign refusal, early exit and non-int PIDs. |
| Docs | clean | Docstring and handoff match the code. |
| Pre-existing INT failures | confirmed unrelated | `test_closed_capability_inventory` fails on the extra rows `automatic_review.read_ranking` and `wp8_live._validate_preview_receipt`. Neither file nor the test is in the diff, and the delta adds no parser call. `test_unowned_library_loader_refuses_before_transformers_import` passes in isolation (both params). |

## Commands and results

Environment: canonical `.venv` Python with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1` and `PYTHONPATH=<worktree>/src`. The import origin was asserted as the worktree `src`, and the `ANTHROPIC_*` variables were unset.

| Check | Result |
|---|---|
| `pytest tests/unit/test_precision_owner_tree.py -n 2` (slot limiter) | 22 passed (baseline for mutants) |
| `pytest test_json_depth.py::test_closed_capability_inventory test_r3_precision_a2_fix1.py::test_unowned_library_loader_refuses_before_transformers_import -n 0` (slot limiter) | 1 failed (the inventory drift, as in the handoff), 2 passed |
| Live Windows job probe (CPU only; `WindowsJob.spawn_project_python` of the canonical venv python; child spawns a breakaway grandchild and a normal grandchild) | `popen_pid` 45524, `interp` 59164 (ppid 45524) in the observed set, breakaway PID 18356 in the observed set, parent PID not observed, `after_exit` `[]` |
| Reviewer mutants on a copied tree (`src`, `tests`, `configs`, plus `pyproject.toml`), focused test file only | R1 `isinstance` instead of the exact-int check: SURVIVED (F2). R2 editor Windows branch polls `()`: KILLED. R3 FLUX seed `set()` instead of `{pid}`: KILLED. |

## not_run

- Delta suite (`test_flux2_smoke`, `test_editor_smoke`, `test_r3_precision_a2_fix1`, `test_json_depth`): already run by the author on the same bytes, and I had no concrete suspicion (decision 120).
- Ruff and mypy: no suspicion; the author ran them.
- Order-dependent reproduction of the qwen_embedding failure: costly. The isolation pass plus the unchanged files are enough to show it is unrelated.
- Linux procfs and PID-reuse behaviour: no Linux host. That part is reasoned.
- Live GPU requalification: out of scope (no GPU).

Scratch `.tmp/precfix-review/` was removed after the run. Nothing is left running.
