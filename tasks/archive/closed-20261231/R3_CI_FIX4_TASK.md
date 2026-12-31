> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX4: CI run 38786321642 failures (2026-10-16)

Brief: `.tmp/pm-state/briefs/ci-fix4.full.md` (main checkout). Worktree `.tmp/worktrees/r3-ci-fix4`, branch `r3-ci-fix4-20261016` at `af4abce4`.

## Plan (Step 0: trivial)

1. Run each failing test file once at base with the canonical `.venv` interpreter; record what still fails.
2. Root-cause each failure from its error text and the commit that changed the behaviour.
3. Update stale fixtures/tests to the reviewed schema (security tests keep the same cases); STOP on any `src/`/`configs/` defect.
4. Diagnose the Windows timeout (8) by measuring, not by raising the timeout.
5. Run `test_slot` on changed files and neighbours, then ruff/format/flake8/mypy once; write `## Report`.

## Report

Result: all 8 listed items green at the worktree head; **no `src/` or `configs/` change**, test-only edits (6 files). Base run of the seven pytest files: 42 failed / 644 passed / 13 skipped (the CI's 36 on Ubuntu plus the embedding rows the batch moved). Root cause of every failure in 1-5 is svcres B1 `73063dc0` (decision 364/373): the managed embedding moved from `knowledge.embedding`/`knowledge.embedding_service` to the standalone `embedding.engine`/`embedding.api` section, and `device_ids`/`worker_count` became the derived `resources.gpu_ids`/`workers_per_gpu` (old keys refused by name). The product still enforces every property tested (verified below), so these are stale fixtures, not defects.

| # | Test | Cause (commit) | Fix |
|---|---|---|---|
| 1 | `test_loopback_composition_security.py` `[embedding]` p2/p4/p6/a3 | `_profile` (imported from the test_security file) read `raw["knowledge"]["embedding_service"]`; embedding profile has no `knowledge` (73063dc0) | Listener is `raw["embedding"]["api"]` in `_profile` and the p4 lambda; same 6 listener-bind refusals, same cases |
| 2 | `test_loopback_test_security.py` `[embedding]` x2 | same `_profile` plus `resolved.settings.knowledge.embedding_service` | `raw["embedding"]["api"]`; `resolved.settings.embedding.api` (asserted non-None) |
| 3 | `test_r3_precision_a2_fix1.py` embedding_server, cli, embedding_live_smoke, knowledge_server | probe loaded `dev.yaml` and called `assemble_knowledge_runtime_settings`; embedding hosts now call `assemble_embedding_service_settings` on the standalone section (73063dc0, cli.py/embedding_live_smoke.py). `knowledge_server` no longer starts an owned torch policy: the curator refuses a hosted engine (`IN_PROCESS_EMBEDDING_REFUSAL`, decision 364(3)) | Probe (`tests/fixtures/precision_entrypoint_probe.py`) loads `configs/services/embedding.example.yaml`, sets `embedding.engine.allow_tf32`, uses `assemble_embedding_service_settings`; the `knowledge_server` param (2+2 rows) is dropped because the property no longer exists there; its refusal is a new test (see 4) |
| 4 | `test_r3_precision_a2_followup.py` settings/constructor, profile topology, bypassed topology | `device_ids`/`worker_count` extra-forbidden on `ManagedEmbeddingSettings`/`KnowledgeEmbeddingSettings`; worker count is `len(gpu_ids)*workers_per_gpu`; `embedding_server` has no `assemble_knowledge_runtime_settings` | Topology is built through `resources` (`embedding_resource_block`, 2 workers = 2 GPUs; `share="time_shared"` for the profiles' host lease); the strict `unsupported_precision_topology` refusal is asserted unchanged (settings, constructor via `model_copy(resources=...)`, profile, `serve_managed_embedding_service` before any baseline or composition). New `test_knowledge_listener_owns_no_precision_policy_and_refuses_a_hosted_engine` replaces the old knowledge_server row |
| 5 | `test_r3_precision.py` tf32 digest + strict refusal | tests read `payload["knowledge"]["embedding"]` from `embedding*.example.yaml` (73063dc0) | `payload["embedding"]["engine"]`; same bad values (`"true"`, 1, None) refused, same bool dtype cases and gemma float16 refusal |
| 6 | `test_config_key_effect.py::test_exemptions_are_not_stale` | already green at base `af4abce4` (fixed earlier in the batch); no exemption removed | none |
| 7 | `test_b3_response_boundary.py` reflected-error projection | already green at base; none | none |
| 8 | `test_r3_e2e_add_review.py::test_add_dom_export_executes_offline` | Windows CI only, one occurrence: the Node child hit `timeout=15`. Not reproducible: 0.24 s call duration on the Windows dev machine (Node v26.5.0); the generated script has no timers, I/O or async (`scripts/r3_e2e/generate_label_page.py` has no `setTimeout`/`setInterval`/`await`/`fetch`), so it cannot block by itself; it is the only Node-spawning test in the suite, i.e. a cold `node.exe` start on a loaded hosted runner | none; timeout left at 15 s (75x margin over measured). Recommend watching one more Windows dispatch before adding a retry or a larger bound |

Checks (once, on the final bytes):
- Base: 7 files, 42 failed / 644 passed / 13 skipped (`.tmp/ci-fix4/run1.txt`).
- Final via `test_slot`, `-n 2`: loopback x2, `test_r3_precision*.py` (7 files), `test_config_key_effect`, `test_b3_response_boundary`, `test_r3_e2e_add_review`, `test_embedding_server`, `test_embedding_live_smoke`: **928 passed, 13 skipped** (the same platform/optional skips; no failures).
- `ruff check`: All checks passed. `ruff format --check` (6 files): "6 files already formatted". `flake8` (6 files): no output. `mypy --platform win32` and `--platform linux` (repository config, `src/image_correction`): "Success: no issues found in 330 source files" each.
- EOL: `eol_check.py --fix` restored LF on `test_r3_precision.py` after a scripted edit.

`not_run`: mutants (test-only change; no `src` line changed); full suite (worktree rule, CI is canonical); Windows/Ubuntu CI dispatch (PM); GPU/live (none in scope).

Configuration impact: None. Only test files changed; no config key, default, profile, listener or literal added or altered. Configuration audit: no new/changed service or backend; the existing override/refusal tests for the embedding `resources` block (svcres B1) are unaffected and the tf32 and topology refusals are retained as above. Retained literals in the changed lines are `test-only`.

Notes for the next agent: the `knowledge_server` precision-startup rows were removed on purpose (decision 364(3), 73063dc0), not weakened; `embedding_server` and `cli` keep the second-policy refusal rows. Scratch under `.tmp/ci-fix4/` deleted at handoff except the cited base-run log `run1.txt`.
