> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX3 task (R-261 delivery; decisions 259, 277)

Brief marks the task `trivial`. Plan: (1) run the failing tests at the base; (2) root-cause each;
(3) fix test or fixture only, STOP on any `src/`/`configs/` defect; (4) rerun through `test_slot`;
(5) ruff/format/flake8/mypy once on changed files.

## Report

| # | Test | At base | Cause | Fix |
|---|---|---|---|---|
| 1 | `test_auto_reference_a9::test_retry_digest_changes_only_in_auto_mode[linux-h200]` | green | Stale pin already re-pinned by the later svcres/gate-accent sync | none |
| 2 | `test_auto_reference_off_golden::...verifier_trust[dev, linux-h200]` | green | Same as 1 | none |
| 3 | `test_auto_reference_reader_inventory` (producer test + 12 negative controls) | red | `GenerationPipeline.validate_submission` calls its own `_resolve` (name collision with the producer name, not a reader); added by 7b029f23 (R3-REQUEST-V2 B3+B4). The controls failed only because they assert the unmutated baseline first. | Added row `("generation_pipeline.py", "validate_submission", "_resolve"): 1` with a comment; no pattern widened |
| 4 | `test_flux2_generation_a2::test_no_listener_generation_identity_check[True]` | red | The `output_geometry_fits_the_client` validator (`generation_registry.py:402`) checks the profile's 1024x1024 geometry against the test's tiny 32x32 FLUX request policy (max_side 64). Test fixture stale, not a product defect: the committed profile is consistent with its own generator limits. | Test now sets the generator's `output_geometry` from `generator_output_geometry_payload(client)` after swapping the request policy |
| 5 | `test_json_depth::test_closed_capability_inventory` | red | New `loads_bounded(evidence_document, max_depth=MAX_STORED_JSON_DEPTH)` reader in `knowledge_name_match.concept_name_keys`, added by 8c510864 (R3-NAME-IDENTITY). It uses the bounded loader, so no bypass. The `_error_code` / `_read_error_code` / `_refused_error_body` rows named in the brief are not in the diff at this base. | Added a BOUNDED row to `tests/fixtures/r3_depth_inventory.json` (after `knowledge_import.py`, sorted position) |

| 6 | `test_h200_profile` (9 tests: topology, embedding-outside-host, managed-sections, hypothesis subset) | red (9 failed, 73 passed) | Fixtures passed `device_ids`/`worker_count` to `knowledge.embedding`, removed by svcres B1 (e8394184, shared `resources` block). Committed profile `linux-h200.yaml` already uses `resources`, so it is not affected. | New helper `_select_embedding_gpus` sets `resources.gpu_ids` (sorted: the schema requires unique ascending ids) and `gpu_vram_budget_bytes` keys equal to `gpu_ids`; the refusal test uses it too. 82 passed |

Checks (once, on changed bytes):
- `test_slot` pytest: a9 + off_golden + flux2_a2 + json_depth selected tests 21 passed; reader_inventory + json_depth full files 184 passed; after the final typing edit the flux2 identity test passed (2 passed).
- ruff check, ruff format --check ("2 files already formatted"), flake8: clean on both changed Python files.
- mypy on the two test files reports many errors that were already in the repo (tests are untyped); the one error on a line I touched (indexed assignment on `object`) was fixed with an `Any` local. The remaining line-396 error is an existing line.
- Platform: pure AST/JSON/YAML comparisons; no path separators involved (`as_posix` already used). Not run on Linux locally.

`not_run`: targeted mutants (test-only change, no non-test line changed); full suite (worktree rule); Ubuntu run (CI is canonical).

Configuration impact: `None` (test and fixture only; no `src/` or `configs/` change). Configuration audit: no rows apply; no literal added besides test expectations (`test-only`).

Scratch `.tmp/ci-fix3/` deleted; no process left running.
