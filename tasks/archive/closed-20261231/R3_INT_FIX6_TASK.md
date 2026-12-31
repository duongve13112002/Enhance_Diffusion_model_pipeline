> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-INT-FIX6 attempt 1 (sonnet-intfix6, Sonnet 5.5, high)

Branch `r3-int-fix6-20261011` on INT `57189de4`. Changes unstaged for the PM. Freeze log: `.tmp/pm-state/freeze-full-20261011.log` (121 failed, 98 errors).

## Failure classification (every failing file of the log)

| Tests (count) | Cluster | Root cause | Fix | Evidence |
|---|---|---|---|---|
| `test_dino_artifacts_backend::test_backend_preserves_lease_error_code[conflict-*]` (leak source) | A | Runs the real `TransformersDinoBackend.load()` on the real torch. `apply_precision` writes `backends.cudnn`/`cuda.matmul` `fp32_precision` and nothing restores it. | `tests/support/precision.py::preserved_real_torch_precision()` wraps the load (parents restored before children). No production change. | before: `pytest -p no:xdist test_dino_artifacts_backend.py test_r3_precision.py` = 14 failed; after = 135 passed |
| `test_r3_precision` (14), `_fix1` (17), `test_qwen21_qualification` (16), `test_editor_smoke` (12), `test_embedding_gemma2_backend` (54 err), `test_qwen_embedding_backend` (10 err), `test_sam3_adapter` (34 err), `test_editor_safetensors` (11 of 12) | A | Cascade: later tests on the same xdist worker saw non-neutral CUDA selectors (`unsupported_precision_baseline`) | same fix | each file alone, together `-n 2` |
| `test_editor_step_telemetry` (4), `test_r3a1_prompt_settings` (3), `test_images_edit_transport` (2) | A-like (not a leak) | SDXL torch doubles lacked the selector surface and snapshot injection; two files were missing from the `tests/conftest.py` labelled-ownership set | doubles gain `backends=precision_backends()` and `get_float32_matmul_precision`; `selected` gains the three files (plus `test_editor_smoke_validation.py`); one shared torch in the negative-prompt test | files alone and together |
| `test_editor_smoke_validation` (1) | D | child payload dropped the new `precision_owner` field | test child dict carries it | file alone |
| `test_sam3_process` (20), `test_sam3_worker` (10), `test_windows_atomic_job_launch` (6) | B | Worktree has no `.venv`; `project_python()` needs `<root>/.venv` | `tests/support/project_venv.py::build_project_venv_root` (test-owned minimal venv, INT-FIX5 precedent); `worker.sys.prefix` patched in the worker test; synthetic vs real-child roots split in the Windows test | files alone and together |
| `test_editor_safetensors::test_comment_examples_validate` | C | D3 comment parser took every `# ` line to EOF, so the later GEN-CONFIG comment of the Qwen example entered the YAML | stop at the first non-comment line (`itertools.takewhile`) | file alone |
| `test_r3_sqlite_generation_json::test_worker_result_depth_refuses_before_model_parser` | E | `_decode_generation_result` reads `self._admission` before the depth-bounded parser; the `object.__new__` double lacked it | double sets `_admission = object()` (guard unchanged) | file alone |
| `test_b3_response_boundary` (1) | D | stale sentinel: deep body now refused by the typed R3-D `ServiceInfoRefusedError` ("nesting") | asserts that error | file alone |
| `test_powershell_path_transport` (1) | D | text-mode reader sweep did not list `vast_host.py` (reviewed addition) | expected set + comment updated | file alone |
| `test_auto_reference_atk_table` (1) | D | row `A1-T8-R1-F7` named a renamed test | row names `off_golden::test_off_mode_profile_digests_include_explicit_verifier_trust` and `::test_off_mode_gate_bytes_equal_the_base_bytes` | file alone |
| `test_r3_gen_enhance_deadline::test_an_attempt_cancelled_from_outside_still_fills_the_timing_sink` | F | wall-clock sleep raced the timer resolution | event-driven (cancel after the attempt signals it started) | 94 passed; flake source removed |

## G (decision 254, GEN-RESUME A2-1)

`generation_pipeline.py::_flush_record` now persists only `_CALL_EVIDENCE_KEYS` plus `request` and `escalation_job_id`, not `caps_progress` or the whole record (an interrupted flush no longer caps the attempt that re-runs the enhancement). Tests (`test_generation_resume_pipeline.py`): `test_a2_1_a_stop_flush_does_not_cap_the_attempt_that_reruns_the_enhancement` (fails before the fix: `caps_progress == ['enhancement_timeout']`); `test_a2_wait_idle_and_aclose_cover_the_terminal_write_of_a_runner[wait_idle|aclose]` (pins the `_runners` wait; a runner whose terminal `store.finalize` is gated has already left `_tasks`). Module is not evidence-hashed; no hashed module edited; `test_evidence_hash_scopes.py` unchanged.

## H (Gemini `max_output_pixels`): no change

Premise not confirmed. `tasks/R3_GEN_GEMINI_TASK.md` line 90 says "`StrictInt` bounded" with overlay values 16777216 (candidate **bytes**) and 4194304 (pixels); it states no 16,777,216 pixel bound. Code bound: `generation_registry.py:286` `le=268_435_456`, the same parser sanity ceiling as the `openai_images` generator (`config.py:3049`) and `max_input_pixels`; `GeminiEditor` has its own `le=16_777_216` (`config.py:1709`, separate setting).
Official page (https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite-image, fetched 2026-10-11, summary of the page): documents 1K (1024x1024) only, no max pixel or file size; 2K/4K unsupported there, while the pinned google-genai 2.23.0 wire enum still lists 512/1K/2K/4K. So no documented pixel maximum exists to align to. Evidence class: documented (absence of a limit) + code inspection. Left as `configurable`, with the overlay at 4,194,304. Decision for the user (PM decision pending user review): tighten the ceiling to 16,777,216 (= 4K 1:1) only if wanted; it would be an assumption, not a documented limit, so not applied.

## Research evidence

| Source | Raw/summary | Finding | Class |
|---|---|---|---|
| ai.google.dev Gemini 3.1 Flash-Lite Image model page, 2026-10-11 | summary (WebFetch) | 1K only; no pixel/byte maximum | documented |
| `generation_registry.py`, `config.py`, `tasks/R3_GEN_GEMINI_TASK.md` | raw | bounds above | code inspection |
| `dino_backend.apply_precision`, `resources` precision ownership, `tests/conftest.py` | raw | leak and ownership mechanics | code inspection + experiment (repro ordering) |
| freeze log | raw | failure inventory | experiment |

## Checks

| Check | Result |
|---|---|
| each of the 22 touched/failing test files alone (`-p no:xdist`) | all pass (`test_generation_resume_pipeline` 69, `precision_fix1` 89, `sam3_process` 48, ...) |
| the same 22 files together `-n 2` | 1314 passed |
| repro ordering dino + r3_precision | before 14 failed; after 135 passed |
| broad delta set (52 files: generation*, config*, evidence_hash_scopes, off_golden, 8gb_profile, wp12, json_depth, reader_inventory, verifier_select, image_generation, vlm_selection) `-n 2` | 4128 passed |
| ruff check (19 changed py files) | All checks passed! |
| ruff format --check | `19 files already formatted` |
| mypy (project config, `src/image_correction`) | `Success: no issues found in 253 source files` |

Mutants (copied tree, focused tests only): M1 revert `_flush_record` to the whole record: killed (A2-1 test). M2 `wait_idle` waits on `_tasks`: killed. M3 `aclose` waits on `_tasks`: killed. M4 leak helper restores nothing: killed (14 failed in the repro ordering). M5 helper omits `cudnn`/`cuda.matmul` restore: killed (14 failed). Note: a duplicated runner loop of mine briefly shared a basetemp and produced spurious per-file errors; the clean rerun is the evidence above.

## Configuration audit

| Change | Class | Reason |
|---|---|---|
| G `_flush_record` | none | persisted key set is a protocol-bound record shape (`_CALL_EVIDENCE_KEYS` unchanged); no setting added or changed |
| H | none | bound unchanged; `max_output_pixels` stays `configurable` (override test: `test_gemini_generator.py` VALUE_ROWS/refusal row) |
| every test edit | test-only | no runtime value changed; reasons per row in the table above |

## not_run

Full suite (forbidden); mutant for the F event rewrite and the B venv helper (test-only, covered by their file runs); Linux run of the venv helper (symlink branch) and Ubuntu CI.

## Labels

- **Current status:** all log failures fixed or classified; G applied; H unchanged with evidence; unstaged in the worktree.
- **What was already done:** table above; scratch `.tmp/fix6` removed.
- **What the next agent must do:** PM reviews (G is a runtime change in `generation_pipeline.py`), commits, and decides H (optional tightening to 16,777,216).
- **What must not be repeated:** do not run two runner loops with one basetemp; do not edit files with tools that write CRLF (ruff format then rewrites the whole file).
