> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 CI flake: concurrent audit capture writers on Windows (run 44978427151 attempt 2)

Branch `r3-ci-fix-1122d` from c134a033. R-IDs: R-261. Decisions 648, 651.

## Evidence (PM, 2026-11-22)

| Item | Fact |
|---|---|
| Test | `tests/unit/test_audit_failure_capture.py::test_concurrent_writers_of_one_identity_write_exactly_once` (lines 129-146): 8 threads behind a barrier call `writer.save(reply)` with one identity; the expected labels are 7 x `exists` + 1 x `written` |
| CI | windows-latest shard 2, run 44978427151 attempt 2 (job 137094909367, log `.tmp/ci-logs/job-137094909367.log` lines ~883-950 in the root checkout): `AssertionError` at line 144; at least 3 labels were `failed` instead of `exists` (index 4 diff). Attempt 1 hung earlier in the same shard (LIFE01, separate task) |
| Source | `src/image_correction/audit_reply_failure.py:179-226`. `save` maps ANY exception to `failed` (line 190). `_write` resolves the target through `self._paths.resolve(...)` (line 216), then `target.open("xb")`, and catches only `FileExistsError` as `exists` (lines 221-225) |
| PM hypothesis (REFUTED, see Step 0) | On Windows, a second writer's `open("xb")` or the `resolve` of a file another thread has just created or still holds open raises `PermissionError` (sharing violation or pending create), not `FileExistsError`. The losers are then labelled `failed`. Linux never shows it |

## Step 0 (agent, 2026-11-22)

**Root cause (proven, not the PM hypothesis).** No `PermissionError` or any exception: across 4 probes (about 3,000 racing `save` calls, 16 threads, Windows 11, CPython 3.12.10) zero exceptions left `_write`; every `failed` was the plain `return "failed"` at `audit_reply_failure.py:208`, the first `write_site_refusal(...)` returning `"runs"`. Cause: `ProjectPaths.resolve` -> `Path.resolve(strict=False)` -> `ntpath.realpath` (CPython 3.12 `ntpath.py` lines 113-151) probes a missing directory, gets Win32 error 3, builds the path non-strictly with a `\\?\` prefix, then re-probes the unprefixed spelling to strip it; when another thread has created `runs/` in between, the re-probe fails with error 2 != 3 and the prefix stays. Spy log of every prefixed result: `[(3, leaf), (3, leaf), (2, runs), ok, (2, leaf)]`; prefixed results = `failed` labels (32 = 32). `capture_directory_guard._strictly_inside_tree` then compares parts `('//','?','d:',...)` with `('d:',...)` and refuses with `"runs"`. The same guard serves `planner_failure_capture`, so it shares the defect. The `xb` loser path is never reached by the failing losers (they return before `open`).

**Fail-closed invariant.** One identity is written once; a loser reports `exists`; a real write error or guard refusal reports `failed`. The guard compares directories by resolved parts and treats the drive-form extended prefix (`\\?\D:\`) as the same directory as `D:\`; UNC and device `\\?\` forms stay unchanged and refused.

**Plan.** `capture_directory_guard`: one `_path_parts` helper (strips only the drive-form prefix through `paths._without_extended_drive_prefix`) used by `write_site_refusal`, `resolved_overlap` and `_resolved_parts`. Tests in `test_audit_failure_capture.py`: pure prefix equivalence plus UNC/device stay distinct; Windows deterministic injected first-resolve prefix; refusal not loosened; a non-existing-record write error stays `failed`. 3 mutants, 50 repeats, Ruff, mypy.

**Finish line.** Root cause shown (done); deterministic and refusal tests green; 50 repeats of the concurrent test green; class-sweep table; Ruff/mypy clean; scratch removed.

## Results and class sweep (agent, continuation)

**Checks (Windows 11, CPython 3.12.10, this worktree).** 50 repeats of the concurrent test (scratch parametrized wrapper, 8 threads): `50 passed in 1.74s`. Before the fix the probes gave 18-33 `failed` labels per 640-960 saves (16 threads, 40-60 rounds); the 50 repeats were not run on the unfixed code. Focused files: 82 passed (`test_audit_failure_capture` + `test_planner_failure_capture`); earlier 435 passed, 1 skipped on the wider set. `ruff format` reformatted 1 file (the test), then `ruff format --check`: `2 files already formatted`; `ruff check`: `All checks passed!`; `mypy`: `Success: no issues found in 2 source files`.

**Mutants (3 of 3 killed, focused files, scratch copy loaded as the guard module; report `.tmp/auditcap/mutants-report.txt`).** M1 no prefix strip: killed by `test_an_extended_drive_spelling_...`. M2 strip every `\\?\` form (UNC/device too): killed by the same test (UNC/device stay distinct). M3 `_resolved_parts` back to the unstripped form: killed by `test_a_prefixed_realpath_of_the_reference_directories_compares_equal` (written because the earlier tests could not reach a prefixed `realpath` of the reference directories; that gap is reasoning, the pre-test survival of M3 was not run).

**Class sweep.** Defect class: (A) a resolved path compared by parts against another resolved spelling without normalising the Windows drive-form `\\?\` prefix; (B) an exactly-once writer whose loser path maps an OS error other than `FileExistsError` to a label. Class B for `xb` is not reproduced (zero exceptions in about 3,000 racing saves).

| Site | Class | Disposition |
|---|---|---|
| `audit_reply_failure.py` `save`/`_write` (`xb`, label `exists`/`failed`) | A | Fixed through the guard; 50 repeats green |
| `planner_failure_capture.py` `_write` (`xb`, same guard calls, loser `FileExistsError` -> `exists`) | A | Fixed through the guard (same `write_site_refusal`); focused planner tests green; no separate concurrent test exists for it (not added: out of scope, same code path) |
| `capture_directory_guard.py` `write_site_refusal`, `resolved_overlap`, `_resolved_parts` | A | Fixed (`_path_parts`) |
| `capture_directory_guard.py` `CaptureNeighbours.lexical_overlap`, `config.py` (`directory_parts`, `parts_overlap`, `CaptureNeighbours`) | A | Not affected: profile strings only, no `realpath` or filesystem resolve |
| `paths.py` `resolve_project_path`, `outbound_tls.py` | A | Already strip the drive prefix before comparing (`_without_extended_drive_prefix`) |
| `capture_directory_guard.py` `CaptureNeighbours.resolved_overlap` (prefixed directory vs neighbour directories and files) | A | Covered since fix round 1: `test_a_prefixed_capture_directory_still_meets_its_configured_neighbours`; revert mutant killed |
| `audit_reply_failure.py:219`, `planner_failure_capture.py:123` (`target.parent != directory`) | A, latent | Not reachable by the proven mechanism: `directory` exists after `mkdir`, so the only missing component of `target` is the leaf, and both probes report error 2 (or the second succeeds and strips). Not observed in about 3,000 racing saves. Unchanged, not tested |
| `vast_host.py` `resolve_in_root` (`candidate.is_relative_to(resolved_root)`), and `vast_remote.write_local_key` (`target.parent != directory`) | A | Shares the defect: a non-strict resolve of `.secrets/<file>` while another thread creates `.secrets` returns the prefixed spelling, so the path was refused as outside the root. **Fixed** (module-local `_EXTENDED_DRIVE_PREFIX`, because `vast_host` is stdlib-only and imports nothing from the project); test `test_a_prefixed_resolve_of_a_parent_created_meanwhile_is_the_same_path` (injected prefix, plus a refusal for a prefixed outside path); revert mutant killed |
| `audit_service.py:1435` (`resolve(response_directory) != response_directory` after `mkdir`) | A | Safe: compared after `mkdir`, so the directory exists and the first probe succeeds (prefix is stripped) |
| `correction_jobs.py:4472,4500`, `audit_receipt.py:379` | A | Safe: `require_exists=True`, existing paths only |
| `generation_jobs.py:1397,1404` | A | Safe: the artifact root exists at startup, so a missing job directory has one missing component (error 2 on both probes); a created-in-between directory succeeds and is stripped |
| `editor_safetensors.py:843`, `embedding_*_artifacts`, `qwen*_artifacts`, `embedding_live_smoke.py:225`, `reference_retrieval.py:166` | A | Safe: existing snapshot paths, not created concurrently |
| `b3_cluster_smoke`, `cold_start_harness`, `cli.py:690`, `editor_*`, `flux2_*`, `sam3_worker`, `sqlite_driver`, `process_origin` (`Path(sys.prefix).resolve()`, `__file__`, `.venv`) | A | Safe: existing paths |
| `gpu_preflight.py:290,619`, `followup_edit_plan.py:266`, `judging_report.py:350`, `knowledge_infor_import.py:354`, `model_artifacts.py:1614,1629`, `reference_retrieval.py:964`, `visual_verifier.py:1685`, `vast_remote.py:1488`, `vast_remote_session.py:1946` | A | Safe: `strict=True` (raises instead of prefixing), a just-opened existing file, or a single-threaded preflight whose paths are not created concurrently |

Sweep basis (class A): grep of `src/image_correction` for `realpath(` / `.resolve(` on the same line as `==`, `!=`, `relative_to`, `is_relative_to`, `startswith`, `commonpath`, `.parents`, `.parts` (373 occurrences of `resolve(`/`realpath(` in 106 files; the comparison filter returned 46 lines), plus a second grep for `X != directory/resolved/root/target/parent` style comparisons. Each hit was read where the table row says so; the rows grouped as "safe: existing paths" were judged from the line and its function name, not each opened. Reachability criterion: the prefix needs a non-strict resolve or `realpath` of a path with a missing ancestor that is created concurrently (Win32 error 3 on the first probe, 2 on the re-probe). `not_run`: comparisons split over several lines, or a resolved path stored and compared elsewhere, were not enumerated.

**Class B note (not this bug class).** The refuted hypothesis was an exactly-once writer whose loser path maps `PermissionError` (not `FileExistsError`) to a label. It was measured and not reproduced (zero exceptions in about 3,000 racing saves). The earlier round listed these `xb` / `O_EXCL` writers as its sweep; kept here only as a note: `verification_merge.py:396`; `knowledge_store`, `knowledge_curator_pin`, `sprint4_evaluation`, `count_qualification`, `embedding_live_smoke`, `wp8_evaluation`, `qwen_smoke`, `sam3_parity`, `sam3_smoke`, `gemini_reference_smoke` (typed error or verification, no label); `model_artifacts`, `safe_artifact_io` (staging then publish); `claude_client`, `generation_run`, `sam_count_sweep`, `vast_remote_session`, `vlm_diagnostic`, `r1_cli_manifests`, `automatic_add_review_page`, `cli`, `dino_artifacts` and the per-process log files (single writer, errors propagate). The ten `os.open(O_EXCL)` writers (`audit_service`, `correction_jobs`, `generation_jobs`, `gpu_ledger`, `flux2_private_http`, `reference_retrieval`, `vast_remote`, `vlm_evidence`, `knowledge_production`, `external_embedding_probe`) were located by grep only and their loser paths were not read (`not_run`, not this bug class).

## Fix round 1 (Gemini auditcap-rev-1, agent)

| Finding | Plan and result |
|---|---|
| F1 (P1) no test for the prefixed-directory side of `resolved_overlap` | Added `test_a_prefixed_capture_directory_still_meets_its_configured_neighbours` (prefixed directory vs one neighbour directory and one neighbour file, both expect the neighbour key; a non-overlapping neighbour returns `None`). Revert mutant (`parts = directory_parts(os.fspath(directory)...)`) killed: `1 failed, 9 passed` |
| F2 (P2) sweep used class B | Redone as class A (table above). One site shares the defect (`vast_host.resolve_in_root`, reached by `write_local_key`): fixed, deterministic injected-prefix test plus refusal, revert mutant killed (`1 failed, 153 passed`). The class-B rows moved to the note |

**Checks.** Focused files (`test_audit_failure_capture`, `test_planner_failure_capture`, `test_vlm_gaps_1a_capture_overlap`, `test_vast_remote`, `test_vast_host`): `516 passed, 3 skipped` (3 skips: symlink or Linux-only, unrelated). `ruff format --check`: `4 files already formatted`; `ruff check`: `All checks passed!`; `mypy` on the changed modules: 2 errors in `tests/unit/test_vast_remote.py` lines 910 and 918 (`Need type annotation for "not_a_record"` / `"payload"`), in code this round did not touch (my hunk is lines 835-867 only), so pre-existing; the changed source modules are clean. Mutant report: `.tmp/auditcap/mutants-report.txt`.

**Reader visibility.** A loser returning `exists` can see a record the winner created but has not written yet (`xb` creates, then writes). The module contract says the capture is never read back by the pipeline, so nothing depends on it; unchanged.
