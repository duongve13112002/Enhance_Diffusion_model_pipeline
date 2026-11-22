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
| `verification_merge.py:396` (`xb`, loser compares bytes) | B | No label mapping; other errors raise. Unchanged |
| `knowledge_store.py` (`O_EXCL` db, `os.link` blob), `knowledge_curator_pin.py`, `sprint4_evaluation.py:972`, `count_qualification.py:1432`, `embedding_live_smoke.py:668`, `wp8_evaluation.py:600`, `qwen_smoke.py:779`, `sam3_parity.py:425`, `sam3_smoke.py:622`, `gemini_reference_smoke.py:1769,1958` | B | Single-writer evidence or link publication; `FileExistsError` raises a typed error or is verified, other errors raise. No `failed`-style label. Unchanged |
| `model_artifacts.py:1008,1684,1756,1052,1118`, `safe_artifact_io.py` | B | Staging `partial` names, then `os.replace` or no-clobber publish; `model_artifacts` already tolerates `PermissionError` on `nt` for its own lock. Unchanged |
| `claude_client.py:1066,1077`, `generation_run.py:88`, `sam_count_sweep.py:763`, `vast_remote_session.py:1653`, `vlm_diagnostic.py:905,907`, `r1_cli_manifests.py:281`, `automatic_add_review_page.py:276`, `cli.py` (2026, 2028, 2194, 2233), `dino_artifacts.py:243` | B | Single writer per unique name; any `OSError` propagates (no label). Unchanged |
| Log files (`editor_process`, `editor_smoke`, `flux2_*`, `qwen21_*`, `sam3_process`, `sam_count_dump`, `owned_service_diagnostics`, `wp8_live_process`, `b3_cluster_smoke`) | B | One log per owned process; errors raise. Unchanged |
| Remaining `os.open(O_EXCL)` writers (`audit_service`, `correction_jobs`, `generation_jobs`, `gpu_ledger`, `flux2_private_http`, `reference_retrieval`, `vast_remote`, `vlm_evidence`, `knowledge_production`, `external_embedding_probe`) | B | Not read in detail; located by grep only (`not_run`: no read of their loser paths). No evidence of the defect; unchanged |

Sweep basis: grep of `"xb"`, `O_EXCL`, `FileExistsError` and of `capture_directory_guard` importers, plus the loser-path context shown in the table rows read above. The last row is grep-only.

**Reader visibility.** A loser returning `exists` can see a record the winner created but has not written yet (`xb` creates, then writes). The module contract says the capture is never read back by the pipeline, so nothing depends on it; unchanged.
