> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 CI fix 1122b (run 44972585071)

Branch `r3-ci-fix-1122b` from e19e5b2b (r3-batch-20261011 with native recover-tree). R-IDs: R-261. Decisions 457, 648, 651.

## Failures

| ID | Test | Jobs | Error |
|---|---|---|---|
| F1 | `tests/unit/test_embedding_families.py::test_invalid_family_contracts_fail_closed[values28-max_image_bytes]` | windows shard 4, ubuntu shard 4 | `Failed: DID NOT RAISE ValueError` |
| F2 | `tests/unit/test_embedding_families.py::test_invalid_family_contracts_fail_closed[values30-max_image_pixels]` | windows shard 4, ubuntu shard 4 | `Failed: DID NOT RAISE ValueError` |
| F3 | `tests/unit/test_reference_pass_execution.py::test_whole_reference_hash_tamper_fails_closed` | windows shard 3 only (the ubuntu shard that ran it passed) | `IndexError: tuple index out of range` at line 1146 (`result.multipass_final_verifications[0]` is empty) |

Also: the s-cifix worker warned that `ruff format --check` flags `tools/agent-workflow/tests/test_codex_hooks.py` lines 451 and 903.

## Known context

- 8ddc7247 removed the source ceilings `MAX_EMBEDDING_IMAGE_BYTES` / `MAX_EMBEDDING_IMAGE_PIXELS` on profile values (decision 457 defect).
- d413c233 moved the upper bounds into profile cross-checks: `KnowledgeSettings._validate_image_channel` (image channel limits <= `knowledge.import_limits`) and `KnowledgeEmbeddingSettings._validate_image_decode_budget` (decoded batch fits `resources.ram_budget_bytes`). The tests are in `tests/unit/test_embedding_gemma2_config.py` and `tests/unit/test_image_channel_config.py`.
- F3: the PM suspects a real wall-clock deadline in the `execute` helper (line ~308; `time.monotonic()` at line ~448, `pass_timeout_seconds: 1.0` at line ~379) on a slow Windows runner. This is unconfirmed.

## Step 0

Unknowns: none blocking. Git was not read (brief: Git forbidden); the removed-constant sweep uses grep on the current tree.

### Root causes

- **F1/F2 (confirmed).** `src/image_correction/embedding_families.py:276-279` now refuses only `< 1` for `max_image_bytes` / `max_image_pixels` (no source ceiling, decision 457). `tests/unit/test_embedding_families.py:178` (`268_435_457`, values28) and `:180` (`67_108_865`, values30) still expect an upper-bound refusal, so `DID NOT RAISE`. The upper bound now belongs to the profile cross-checks (d413c233).
- **F3 (confirmed from code, not reproduced on a slow runner).** `reference_pass_execution.py:386` sets `pass_deadline = now + pass_timeout` and `:582` sets `whole_deadline = now + pass_timeout`; the `execute` helper passes `pass_timeout_seconds: 1.0` (`test_reference_pass_execution.py:379`). `correction_pipeline.py:2512-2515` (`_stop_result`) compares the real `time.monotonic()` (default of `CorrectionPipeline(monotonic=...)`, `:1065`; `correction_composition.py:569/587/632` do not inject a clock) with `work.deadline_monotonic` and returns `TIMED_OUT` once a pass or the whole check takes more than 1 s of real time. A timed-out pass returns `_chain(..., ())` (`reference_pass_execution.py:514`/`:367`/`:373-385`), i.e. an empty `multipass_final_verifications`, so `[0]` raises `IndexError`. A slow Windows runner (image decode, Pillow, composite) can exceed 1 s per pass. The source is correct; the test budget is the defect.

### Plan

1. F1/F2: delete the two upper-bound rows (lines 178 and 180); keep the `0` rows. Coverage of the upper bound: `test_image_channel_config.py::test_the_image_bounds_follow_the_import_limits_not_a_source_ceiling` (bytes and pixels, bound vs import limit), `test_embedding_gemma2_config.py::test_image_bounds_cannot_exceed_the_knowledge_import_limits` (pixels vs import limit), `::test_pixel_bound_must_fit_one_decoded_batch_in_the_ram_budget` (decoded batch vs RAM budget) and `::test_request_body_bound_must_carry_one_maximum_size_image` (bytes vs request body). No new test needed.
2. F3: `execute` gets explicit `pass_timeout_seconds` (default 60.0, the value the sibling helper `test_auto_reference_stage._references` already uses) and `deadline_seconds` default 3600.0, so no pass window can elapse in a test. Add a regression test that the whole-verification path survives a pass that takes longer than the old 1 s window (a controlled slow editor double), and that a spent window still yields the empty chain (guards the mutant).
3. `ruff format` on `tools/agent-workflow/tests/test_codex_hooks.py` only if it still flags.

Finish line: the three CI tests pass; sweep table below; no source ceiling re-added; no assertion loosened; no Windows skip; ruff format clean; scratch removed.

## Result

Changed: `tests/unit/test_embedding_families.py` (two upper-bound rows removed, `0` rows kept), `tests/unit/test_reference_pass_execution.py` (`execute` takes `pass_timeout_seconds`, default 60.0, and `deadline_seconds` default 3600.0; new test `test_a_spent_pass_window_never_yields_a_whole_verification`; the F3 test asserts a non-empty chain with the reason codes before indexing), `tools/agent-workflow/tests/test_codex_hooks.py` (`ruff format` only). No `src/` change, no source ceiling re-added, no assertion loosened, no skip.

F3 evidence: the slow-editor test (editor sleeps 0.4 s, window 0.1 s) reproduces an empty `multipass_final_verifications` from real elapsed time. A 1e-9 s window did NOT time out (coarse Windows `monotonic` tick), so only a lower-bound sleep proves it. The CI runner slowness itself was not observed; that part is an inference from the code path.

### Class sweep

| Class | Test / file | Finding | Disposition |
|---|---|---|---|
| F1 | `test_embedding_families.py` values28 (`max_image_bytes=268_435_457`) | expected the removed ceiling | row removed; covered by `test_image_channel_config.py::test_the_image_bounds_follow_the_import_limits_not_a_source_ceiling` and `test_embedding_gemma2_config.py::test_request_body_bound_must_carry_one_maximum_size_image` |
| F2 | `test_embedding_families.py` values30 (`max_image_pixels=67_108_865`) | expected the removed ceiling | row removed; covered by the same channel test, `test_image_bounds_cannot_exceed_the_knowledge_import_limits` and `test_pixel_bound_must_fit_one_decoded_batch_in_the_ram_budget` |
| F1/F2 | grep of `MAX_EMBEDDING_IMAGE_*`, `268_435_457`, `67_108_865` in `*.py` | no other test expects them (only unrelated YAML values) | none; the 8ddc7247 diff was not read (Git forbidden), so other removed `le=` caps are not enumerated: `not_run` |
| F3 | `test_reference_pass_execution.py`: every test calling `execute` (`:459`-`:902`, `:1145`) | all ran with a 1.0 s real-clock pass window | fixed in the helper (window 60 s, deadline 3600 s) |
| F3 | `test_middle_timeout_never_returns_completed_partial_edit` | timeout is an editor double raising `TimeoutError`, no elapsed time | none |
| F3 | `test_sync_inline_vlm_timeout_override_is_bounded`, `test_invalid_inline_vlm_timeout_refuses_before_transport` | parameter checks, no elapsed time | none |
| F3 | tests with `pass_timeout_seconds: 1.0` in settings (old `:1081/:1105/:1130`) | settings or refusal paths, no `execute`, no elapsed-time outcome | none |
| F3 | `test_auto_reference_stage.py`, `auto_reference_doubles.py` | no `monotonic`, `sleep` or deadline use; window already 60.0 | none |

### Checks

- One pytest run (2 workers, root `test_slot.py`) over `test_embedding_families`, `test_reference_pass_execution`, `test_auto_reference_stage`, `test_embedding_gemma2_config`, `test_image_channel_config`: 348 passed, 1 failed (the new test, whose 1e-9 premise was wrong and was replaced); rerun of the new test plus the F3 test: 3 passed.
- Mutants on scratch copies: M1 window 0.1 -> 60.0 in the new test: killed; M2 slow-editor sleep 0.4 -> 0.0: killed; M3 restore the `max_image_pixels=67_108_865` row: killed (`DID NOT RAISE`).
- `ruff format --check` (3 files): `3 files already formatted`; `ruff check`: `All checks passed!`.
- mypy on the two test files: 453 errors in 27 files are environment/pre-existing (untyped imports); the only error in a changed file is `test_reference_pass_execution.py:668` (an unchanged line, shifted by this edit). `test_codex_hooks.py` was format-only and not re-run.
