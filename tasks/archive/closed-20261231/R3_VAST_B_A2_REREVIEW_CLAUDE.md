> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VAST-B attempt 2 delta re-review (Claude)

Reviewer `opus-rereview-vastb`, QA `opus-qa-high`, Claude Opus 5.5, effort high, round 2 of 2 (decision 130). Delta `b385b7e5..3ab89534` only (decision 112 (4)).

**Verdict: ACCEPT.** Every round-1 finding is fixed as a class. I found no P0-P2 issue in the changed lines and no review miss. The eight P3 notes below do not block.

## Per-finding verdicts

| Finding | Verdict | Evidence |
|---|---|---|
| F1: placeholder bound to the manifest | Fixed (class) | `vast_host.py:3581-3626`. An entry is allowed only on an exact name match with a manifest row that is two parts deep, under `.secrets`, ends in `.md`, matches the name pattern and has a lowercase 64-hex sha256. Duplicate rows that disagree allow nothing. The file must be a regular file of at most 64 KiB whose hash matches. Probes: a case variant (`readme.md`) gives `secret_file`; a Cyrillic look-alike name gives `secret_file`; a look-alike manifest row does not bless the real name; a non-`.md` row, a nested row, a backslash row and an uppercase-hex row are all ignored; a manifest that is a directory allows nothing; an oversized file with the same prefix gives `secret_placeholder_modified`. The tracked `MANIFEST.json` row `eb707d77…` equals the sha256 of git blob `0213251b` (2625 B, read from the object store; `.secrets/` was never opened). |
| F2: key set covers the whole profile | Fixed (class) | `serve_common.sh:267` passes `--profile "${REMOTE_PROFILE}"`; `vast_host.py:3676` derives every service `key_file` from the profile and rejects an escaping path, an empty set and the HF token. Tests run the real `serve_common.sh` with only `take_runtime_lock` stubbed (`test_vast_kit.py:556,568`), and the real helper on the cloned host (`test_vast_remote_session.py:417-427`). An unexpected key and a key for a service outside the profile both fail. |
| F3: cleanup on every exit path | Fixed (class) | `vast_remote_session.py:1657-1715`. Each teardown action runs inside `attempt`, which catches `KeyboardInterrupt`, `SystemExit` and `Exception`; `run()` prints the destroy line once, in `finally`; the CLI exits 130. I raised Ctrl-C at foreign-credentials, store-token, session-start, run-hold, gpu-used, run-plan, probe-references, gpu-free, the first teardown stop, `watchdog.halt` and the local e2e, and also tested a lost tunnel. Every case ended with no local keys, host `.secrets` reduced to `['README.md']`, the destroy line printed once, no tunnel alive and the supervisor closed. In the local e2e case the child process was killed. Stale keys: the session refuses without `--discard-stale-keys` (`:779-800`) and replaces them with it (tracked f3 tests). |
| F4: a closed supervisor never respawns | Fixed | The lock and `_closed` flag in `_require_open` are checked before each spawn (`:260,331`). Teardown calls `request_halt` then `tunnel-close`, and only then waits on the watchdog (`:1678-1684`). Mutant M3 shows the tracked test enforces this order. |
| Gemini P1: hold mode fails closed with several keys | Fixed | This is the same root cause as F2, and the same fix closes it. |
| Gemini P3: printed stage command | Fixed | `make_bundle.sh:55` now includes `--confirm-live`. |

Regression and byte checks on the 10 changed files: no CR, no BOM, final LF; `bash -n` passes for both scripts; git eol is `i/lf w/lf`. All expansions in `serve_common.sh:267` are quoted.

## P3-2 answer: does the e2e step call the VLM?

**Yes, once per generated job, for requirement planning.**
- `scripts/r3_e2e/run_generation_e2e.py:960-985` builds `requirement_audit_runtime_from_settings`, which requires an enabled planner (`requirement_runtime.py:185-218`).
- Every job that is not resumed runs `stages.plan(context)` (`generation_pipeline.py:2236-2242`). That calls `plan_generation_prompt(self._planner, …)` (`generation_pipeline_runtime.py:377-384`), which awaits `service.plan(invocation)` (`generation_planning.py:68`).
- The base config enables `requirement_planner` with `provider: qwen-requirement-planner` (`configs/external-sglang-qwen-image-2-1.example.yaml:283-288,838-857`). It is rendered to the tunnelled VLM.

So `keep_for(local_e2e)` (`vast_remote_session.py:1580`) must keep holding the VLM; do not narrow it to `requires_services`. See P3-d.

## New findings (all P3, nonblocking)

| # | File:line | Observed → impact | Minimal fix |
|---|---|---|---|
| a | `vast_remote_session.py:328-342` | After `close()`, the reconnect loop catches the `VastRemoteError` from `_require_open` and keeps sleeping through the remaining backoffs. It never spawns, but the watchdog thread can outlive the halt join. | Re-raise when the supervisor is closed. |
| b | `vast_host.py:3676` vs `vast_remote.py:248` | The host accepts `.secrets/openai-api.key` as a profile key name; the local `_key_file` rejects it (probe). Today this is fail-closed, because the local loader refuses such a profile first. | Share the provider-name rejection. |
| c | `_wait_pids_gone` memory-delta fallback (`:1170`) | Can pass falsely if other residents changed after the baseline. This is still better than the vacuous pass in attempt 1, and the final stop also runs `gpu-free`. | Record the false-pass risk, or require the PID check when PIDs are available. |
| d | `configs/vast/l40s-remote.json:162` | The e2e step's `requires_services` is `["sglang"]` and omits `vlm`. If the VLM is down, the step fails late instead of being marked `not_run`. | Add `"vlm"`. |
| e | tests | No tracked test binds the tracked `.secrets/README.md` bytes to its manifest row. A future README edit would break every session; this is fail-closed. | Add a test that compares the git blob hash with the manifest row. |
| f | `test_vast_kit.py:568` | The refuse test asserts only that the findings are non-empty. | Assert the exact kind and name. |
| g | `teardown` | An interrupt that lands *between* two `attempt` calls skips the remaining actions; `run()` does not retry teardown. The window is tiny. | Wrap the whole action list, or re-enter the remaining actions once. |
| h | `teardown` stop | After Ctrl-C during a remote stop, the remote holder can keep running until its own deadline. The key is still scrubbed. | Document it, or retry the stop once. |

Trust boundary, documented and not a finding: if someone edits `MANIFEST.json` on the host, it can bless a `.md` credential (probe returned `[]`). The host already runs the helper code itself, so the manifest is no weaker than that code.

Mutation test gap, P3: mutant M2 below survives the tracked tests. Only the scratch probe `test_p_f1_non_md_row_ignored` kills it. Exploiting it would need a non-`.md` `.secrets` file to be tracked and listed in the manifest. Fix: promote that probe to a tracked test.

## Probes and mutants

Scratch copy: `git archive 3ab89534` of `src tests configs scripts` into `.tmp/vastb-rereview/copy`. Two deviations: I also extracted `pyproject.toml` and `MANIFEST.json` with `git show`, because the tests need them. Every run used `test_slot.py`, the project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `-o pythonpath=<copy>/src` and `-n` ≤ 2.

- Probes, `test_rr_probes.py` (scratch only): 23 passed, 1 skipped (symlink case: no symlink privilege on Windows).
- **M1** (`vast_host.py:3608`, conflicting rows become last-wins): **killed**, by `test_crd_malformed_or_conflicting_manifest_entries_allow_nothing`. Run: `1 failed, 71 passed`.
- **M2** (`:3604`, `.md` suffix check dropped): **survived** the tracked tests (`72 passed`); killed by probe `non_md`. Recorded as a P3 gap above.
- **M3** (`vast_remote_session.py:1682`, early `tunnel-close` removed): **killed**, by `test_f4_teardown_closes_the_supervisor_before_it_waits_for_the_watchdog`. Run: `1 failed, 13 passed`.
- An earlier M1 candidate was equivalent: moving `remote_dirty` after push changes nothing, because session-start already sets it. Discarded.

After each mutant was reverted, the sha256 of the scratch copy matched the commit blob.

## not_run

- Full suite: worktrees do not run it; Ubuntu CI is canonical.
- Ruff and mypy: run by the author; I had no concrete suspicion.
- Real ssh, Vast and network: forbidden.
- Symlink probe: no OS privilege.
- Bash-based multi-copy mutant setup: denied by the permission mode, so I applied the mutants one at a time with Edit on the single scratch copy.
