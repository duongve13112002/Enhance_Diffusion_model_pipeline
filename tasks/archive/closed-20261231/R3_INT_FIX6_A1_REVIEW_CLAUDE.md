> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-INT-FIX6 a1 review (opus-review-intfix6, Claude Opus 5.5, high)

Diff `57189de4..643c06ce` (20 files). Single-pass review (decision 112).

## Verdict

**PASS. No P0-P2 findings.** Every changed test was stale: the production behaviour changed on purpose in a merged, reviewed task, named per row below. No test edit hides a regression. G is correct and does not drop any field a resume reads. The cluster A leak fix is test-only, restores the real-torch snapshot exactly, and leaves the production baseline check fail-closed. H evidence holds. There are two P3 test-hygiene items and four notes. None of them blocks.

## Findings

| # | Sev | File:line | Input / command | Observed vs expected | Minimal fix | Proof | Class and sibling sweep |
|---|---|---|---|---|---|---|---|
| 1 | P3 | `tests/unit/test_r3_gen_enhance_deadline.py:536,546` | Any regression where `harness.run()` raises or returns before the `slow` context sets `loading` (for example, the enhancer fails before the cold load) | `pytest.raises` fails, then `finally` runs `await canceller`. `canceller` is blocked in an unbounded `await loading.wait()`, so the test hangs. Nothing bounds it: there is no pytest-timeout and faulthandler timers are banned. CI would hit its 90-minute job limit instead of reporting the failure. Expected: the test fails promptly. | In `finally`: `canceller.cancel()`, then `with suppress(asyncio.CancelledError): await canceller` (or bound the wait with `asyncio.wait_for(loading.wait(), 30)`) | reasoned: code path at lines 533-546 | Unbounded wait in test teardown. Sweep: the two new G tests bound every wait (`wait_for(..., 30)`, `release.wait(timeout=30)`, `to_thread(at_write.wait, 30)`); nothing else in the diff waits without a bound. |
| 2 | P3 | `tests/unit/test_r3_gen_enhance_deadline.py:549` | n/a (assertion strength) | The lower bound `local_total_seconds >= 0.04` became `>= 0`. The test's intent survives: the cancel lands during the load, `timer_fired == "cancelled"`, the sink is filled and `STARTUP_TIMING` is reset. But it no longer shows that the sink measured the elapsed time; a sink that always wrote `0.0` would pass. | In the canceller, after `loading.wait()`, sleep a test-owned 0.05 s and assert `local_total >= 0.03` (a margin for the Windows clock resolution), or bracket the call with `time.monotonic()` and assert `0 < local_total <= elapsed` | reasoned | Weakened timing assertion. Sweep: no other changed test lowers a numeric bound. |

Notes (no claimed wrong result; for the PM at integration, decision 111):
- N1 (wording): `test_auto_reference_atk_table.py:188` says the off-golden test was renamed in "GEN-RESUME a1". It was renamed in R3-CLAUDE-PROVIDER a1 (`d8839ac5`, decision 194a), which also re-pinned the profile digests on purpose. The row now truthfully maps T8 to the current off-mode tests: mode `off`, both synthesize flags false, the pinned profile digests, and the gate bytes equal to the `6eb159b` base.
- N2 (wording): `test_r3_sqlite_generation_json.py:58` says a neutral `_admission` is "neither a FLUX.2 nor a Qwen backend". Any admission that is not FLUX.2 takes the Qwen default identity (`editor_process.py:682-689`). The test is still correct, because `validate_json_bounded` (line 691) refuses before the identity is used.
- N3 (residual, outside the diff): the real-torch DINO `load()` in `test_backend_preserves_lease_error_code` also leaves the process-wide `torch.set_num_threads(cpu_threads)` (`dino_backend.py:275`) on the xdist worker. So does the `_load_sync` test in `test_dino_fix_round.py` (about line 100). This does not affect precision checks; a candidate is to extend the helper to restore `get_num_threads()`.
- N4 (design residual, outside the diff): DINO `apply_precision` writes process-global selectors outside the R3-PREC owned policy and never restores them. In production only `dino_server.py`, `dino_service.py` and `dino_smoke.py` load it, and no owned-precision initializer runs in that process (`grep initialize_owned_torch_precision`), so there is no collision. If DINO were ever co-hosted with an owned component, the baseline check would refuse (fail-closed) rather than run silently.

## G (decision 254) check

- Only `_run` calls `_flush_record`, under `self._resume and run.shutdown ...` (`generation_pipeline.py:2181-2194`). Fail-policy behaviour is byte-identical, and `_advance`, `_save_progress` and `_merge` are unchanged.
- Fields the flush no longer writes, by where they are read on resume:
  - `caps_progress`: written by every `_advance` under resume (line 1556). Mid-stage caps are added only before the next advance (planning, retrieval, `prompt.cap_reasons` at 2275) or at stage end (2693/2700, deadline paths that do not flush).
  - `resume_artifacts.plan`/`prompt`, `licence`, `planner`, `retrieval`, `prompt`: persisted by the next `_advance`. A stop before that advance leaves the stored state at the earlier stage, which re-runs that stage and never reads the unflushed names (`_resume_point` 1885-1920). The re-run stores its documents under the new epoch ordinal.
  - `ranking`, `generation`, `automatic_passes`: recomputed by the re-entered stage.
  - The Claude per-job record: it lives in the stage ledger (`resume_job`, line 606), not in `run.record`.
  - Timing (`run.timeline`): it was not part of the record before the change either.
- Cloud evidence is still flushed. Reviewer mutant R1 (flush without `_CALL_EVIDENCE_KEYS`) was **killed** by `test_f1_a_hosted_job_stopped_and_resumed_keeps_both_call_records` and `test_f1_a_second_resume_keeps_the_records_of_every_attempt` (2 failed, 91 passed; copied tree, `-n 2`, origin asserted to the copy).
- The new tests:
  - A2-1 reproduces the `enhancement_timeout` taint through the stall of `_store_prompt` (stop after the caps were collected, before the GENERATING write).
  - The `wait_idle`/`aclose` test gates `store.finalize` after the runner has left `_tasks`, so a `_tasks`-only wait returns within 0.05 s. The author's M2/M3 kills are consistent with that; not rerun.

## Cluster A check

- `apply_precision` writes `cuda.matmul` and the `cudnn` parent on the real torch (`dino_backend.py:152-161`). The production check `initialize_owned_torch_precision` refuses non-`none` parents (`resources.py:541-545`). This matches the failure "non-neutral CUDA parents".
- Probe (`.venv` torch 2.14.0+cu130, worktree origin asserted):
  - For both policies, `_precision_snapshot` after `preserved_real_torch_precision()` + `apply_precision` equals the snapshot from before.
  - A forced write of a child plus the generic parent is also fully restored.
  - The legacy getter reads `highest` again afterwards.
- Production code is unchanged; the baseline check stays fail-closed.
- Sibling sweep: the other tests that import real torch and touch selectors are:
  - `test_dino_fix_round` and `test_dino_artifacts_backend` at about 398 and 468: doubles, or `apply_precision` patched out.
  - `test_r3_precision*`: `configured_cudnn` restore, owned doubles, or subprocesses.
  - No other leaker was found.
- The three files added to the `conftest` labelled-ownership set follow the existing pattern (module globals restored by monkeypatch, doubles only). None of them holds a refusal test that the simulation could satisfy trivially; `test_editor_worker_entrypoint_rejects_unsupported_process_ownership` refuses on platform.

## Cluster B check (`tests/support/project_venv.py`)

- The helper builds `<project_tmp>/.venv`, which is inside the root. Production `project_python` (`sam3_process.py:173-190`) is unchanged and still resolves `.venv`, `Scripts`/`bin` and `pyvenv.cfg` through `resolve_project_path`. No path outside the root is accepted.
- No silent fallback: if the running interpreter is not a venv, `Scripts/python.exe` and `pyvenv.cfg` are missing under `sys.prefix` and `copy2` raises.
- The `.pth` file puts the worktree `src` before the canonical site-packages, so a child imports the code under test.
- Plain `.pth` path lines do not process the canonical site-packages' own `.pth` files. Any child need for them fails loudly.
- The Linux symlink branch was not run here (author `not_run`; Ubuntu CI covers it).
- The SAM3 worker `wrong_venv` refusal is kept (the prefix becomes the root, not `.venv`).
- The Windows file still separates synthetic roots (validation only) from real roots (a real launcher plus a descendant).

## H check

- `tasks/R3_GEN_GEMINI_TASK.md:90` lists overlay `16777216` for `max_candidate_bytes` and `4194304` for `max_output_pixels`. There is no 16,777,216-pixel bound, so the brief's premise was a misreading. The author is right.
- `generation_registry.py:286` `le=268_435_456` matches the `openai_images` sanity ceiling (`config.py:3049`).
- The operative deployment value is explicit in the overlay (`configs/dev.yaml:479` = 4194304), so the ceiling is a parser sanity bound, not a hidden deployment choice.
- Tightening it remains an optional user decision.

## Evidence scopes

- `tests/unit/test_evidence_hash_scopes.py` is unchanged; it is not in the diff.
- `generation_pipeline.py` is not named by any evidence-hash scope (grep of the scope test and `src`).
- No evidence-hashed module was touched.

## Coverage

| Dimension / file | Result |
|---|---|
| Correctness, G | OK (above), mutant R1 killed |
| Edge and failure paths, G | OK: superseded and store errors unchanged; fail policy untouched |
| Security, secrets | No `.secrets` access; no credential paths in the diff |
| Evidence binding | No hashed module touched; resume refusal paths unchanged |
| Configuration audit | Correct: no setting changed; H bound unchanged and classified |
| Lifecycle and cleanup | Real child tests use test-owned roots under `project_tmp`; P3 #1 is a test-hang hazard |
| Docs | Task file accurate except N1 attribution |
| `test_auto_reference_atk_table` | Stale: rename in R3-CLAUDE-PROVIDER a1 (N1) |
| `test_b3_response_boundary` | Stale: R3-D `fc39fad7` deliberately raises `ServiceInfoRefusedError("error response nesting is invalid")` (`images_edit_qualification.py:1545-1546`, `R3_DEPTH_POLICY_TASK.md:191`) |
| `test_editor_safetensors` | Parser fix only: D3 blocks are contiguous comment runs (flux2 example line 404 onward), so the override is not truncated; the A cascade is covered by the leak fix |
| `test_editor_smoke_validation` | Stale: `precision_owner` is a required field since R3-PRECFIX `9d30e400` (`editor_smoke.py:190-201`) |
| `test_editor_step_telemetry` | Stale doubles: the selector surface and the labelled snapshot verifier (same pattern as `test_local_editor`); intent (step reporting) unchanged |
| `test_images_edit_transport` | Same as above; the transport assertions are unchanged |
| `test_powershell_path_transport` | Stale: `vast_host.default_runner` (`vast_host.py:1193-1207`, R3-VAST-READY) uses a fixed argv, `stdin=DEVNULL`, no `input`/`encoding`, and reads only `nvidia-smi` CSV and package JSON; both call sites (1213, 3316) were checked. Not a new text transport. |
| `test_r3_gen_enhance_deadline` | Flake removed; P3 #1 and #2 |
| `test_r3_sqlite_generation_json` | Stale double (N2); the depth guard is still the refusing check |
| `test_r3a1_prompt_settings` | Stale doubles; one shared torch matches the real single `torch` module (ownership is bound per torch object) |
| `test_sam3_process` | B: test-owned venv root; assertions unchanged |
| `test_sam3_worker` | B: prefix declared for the test root; the `wrong_venv` refusal is kept |
| `test_windows_atomic_job_launch` | B: the synthetic and real roots are split; the real-launcher tests still use a real venv launcher |
| `test_dino_artifacts_backend` | A: leak source wrapped; assertion unchanged |
| `test_generation_resume_pipeline` | G tests: valid; mutant R1 killed by existing F1 tests |

## Checks run

| Check | Result |
|---|---|
| Real-torch helper probe (above) | restored_equal True (both policies), child+parent True |
| Mutant R1 on copied tree, `test_generation_resume_pipeline.py` + `test_generation_resume_store.py`, `-n 2`, via `test_slot.py` | killed: 2 failed, 91 passed |

`not_run`:
- The author's file and delta runs, ruff and mypy (decision 111; no suspicion).
- The cluster A repro ordering (the author's before/after is consistent with the probe).
- A hang reproduction for P3 #1 (reasoned; running it would need a killed hanging process).
- The Linux venv branch (Windows host).
- The full suite (forbidden in worktrees).

Scratch `.tmp/intfix6-review/` removed.
