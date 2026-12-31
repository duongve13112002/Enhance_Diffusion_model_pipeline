> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 batch 3 merge test, QA and docs pass (decision 437; decisions 111, 112, 113; R-261, R-225)

Worktree `.tmp/worktrees/r3-batch3-merge`, branch `r3-batch3-merge-20261022`, head `b7c0394d` on base `a4059c27`. One QA agent, one broad merge test. Nothing committed (the PM commits). No GPU, network, key or paid call. Verdict after the PM-authorized fix round (section "Fix round 1"): **READY**. The merge pass found no integration failure; 21 tests were red from five single-branch defects (F1-F5), F1-F4 are fixed and re-run green, F5 is the expected flake.

## Commands and summaries

Environment: project `.venv` (CPython 3.12.10), `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` = worktree `src` (import origin asserted: worktree `src\image_correction\__init__.py`), basetemp/`TEMP` under `.tmp/qa/`, every pytest through `test_slot.py`.

| Step | Command (abridged) | Summary line |
|---|---|---|
| Shards | `scripts/ci_test_shard.py --index N --total 3` | 258 / 257 / 258 files |
| Parallel part 1 | `pytest -n 2 -m "not serial_lifecycle" @shard1` | `3 failed, 17768 passed, 76 skipped, 3 warnings in 2468.29s (0:41:08)` |
| Parallel part 2 | same, shard 2 | `2 failed, 14647 passed, 29 skipped, 2 warnings in 2133.84s (0:35:33)` |
| Parallel part 3 | same, shard 3 | `16 failed, 19580 passed, 37 skipped, 4 warnings in 2935.06s (0:48:55)` |
| Serial 1 / 2 / 3 | `pytest -m serial_lifecycle @shardN` | `59 passed, 17 skipped` / `620 passed, 25 skipped` / `31 passed, 3 skipped`, 0 failed |
| Rerun once (flake, my 2 test edits, golden) | `pytest tests/unit/test_support_preview_attempt2.py test_auto_bundle_v3_service.py test_route_a_runtime.py test_auto_reference_off_golden.py` | `84 passed, 1 warning in 28.68s` |
| flake8 | `python -m flake8 src tests` | first run: 2 findings (fixed, below); after the fix: no output |
| Ruff | `ruff check src tests scripts`; `ruff format --check src tests scripts` | `All checks passed!`; `1323 files already formatted` |
| mypy | `python -m mypy` (CI invocation) | `Success: no issues found in 395 source files` |
| compileall | `python -m compileall -q src tests` | exit 0 |
| AGENTS == CLAUDE | the CI sync step as `.tmp/qa/sync_check.py` | `sync ok` |
| EOL | `tools/agent-workflow/eol_check.py` | `eol_check: clean` |

Gate tests (all inside the shards, none in a failure list): `test_config_key_effect.py` (config-effect and root-discovery: `test_every_validated_model_is_a_scanned_root_or_a_skipped_root`, `test_extra_roots_are_validated_by_a_discovered_loader`), `test_json_depth.py::test_closed_capability_inventory` (depth inventory), `test_evidence_hash_scopes.py`, `test_ip_host_canonical.py` (the IPv6 test of CI run 39677900514: green on CPython 3.12.10; the dotted-mapped rendering of 3.12.11+ is simulated by the test's own patch of `str`, not run on a real 3.12.11 here), `test_r3_e2e_preflight.py`, `test_r3_e2e_preflight_route_a.py`.

**Golden pins:** `test_auto_reference_off_golden.py` passed unchanged. With route A off no committed profile digest moved, so no pin was recomputed or touched (the `profile_digest.py` step was not needed).

**Not mine:** `git status` shows `tasks/DECISIONS_INDEX.md`, `tasks/STATUS.md` modified and `tasks/archive/DECISIONS_INDEX-*.md`, `tasks/archive/STATUS_R3_2026-10-22.md` new, written at 07:27 while this pass ran; I did not edit them (the PM's budget condensation, presumably). Review them before committing.

## Fixes made (integration and CI-gate only)

None for an integration failure. One CI-gate fix on two single-branch test files, because `flake8 src tests` is a CI step and was red on them:

| File:line | Defect | Fix |
|---|---|---|
| `tests/unit/test_auto_bundle_v3_service.py:33` (was 42) | F401 on the re-exported autouse fixture `test_owned_windows_acl`: flake8 reports a multi-line import on its first line, the `noqa` sat on line 42 | `# noqa: F401  (fixture re-export)` moved to the `from` line, as `test_generation_retrieval_service.py:29` does (R3-LINTFIX precedent) |
| `tests/unit/test_route_a_runtime.py:151-162` | E501 (107 > 100) on the `clients=lambda ... # type: ignore[arg-type]` line | the lambda became `generator_clients()` (same body, same `type: ignore`) |

Both files pass after the edit (rerun above); ruff, format and mypy ran on the final bytes.

## Findings

All red tests were traced to the single branch that owns them (reasoned from the failing assertion and the changed-file list; I did not check out the branches alone). The first pass fixed none (brief: integration failures only); F1-F4 are fixed in "Fix round 1" below.

| # | Sev | Tests (count) | Cause | Minimal fix |
|---|---|---|---|---|
| F1 | P2 | `test_config_r1_edges.py::test_external_knowledge_embedding_retries_are_a_profile_value_that_fits_the_deadline`, `test_knowledge_runtime.py::test_external_embedding_transport_retries_reach_the_runtime_config` (2) | **W1** (`1b9aed3a`) `config.py:6399-6403` `_validate_embedding_retries`: `min(self.api.request_timeout_seconds, *([] ...), *([] ...))` is `min(<float>)` when neither concept route is configured: `TypeError: 'float' object is not iterable` (raised at `config.py:6402`). Any profile with `knowledge.embedding.transport_retries >= 1` and no concept route cannot load (a raw TypeError, not a refusal). Committed profiles keep retries 0, so they load. | `deadline = min([self.api.request_timeout_seconds, *concept_deadlines, *pool_deadlines])` (one list argument) |
| F2 | P2 | `test_claude_count_route.py::test_the_label_pairing_admits_exactly_count_with_its_primary_route` (1) | **W2**: the new role `concept_select_primary` admits `primary_vlm_route`; the property's oracle (`roles` set at line 198, `own` map at line 213) does not know it (`escalation_label_admitted('concept_select_primary', 'primary_vlm_route')` is True, the oracle says False). | add the role to `roles` and `own` (`"concept_select_primary": "primary_vlm_route"`) |
| F3 | P2 | `test_generation_registry.py::test_no_committed_profile_or_example_still_declares_the_root_block` (`KeyError: 'enabled'`, line 852), `test_merged_vlm_escalation_config.py::test_every_committed_profile_with_a_claude_block_declares_the_role_off` (`KeyError: 'roles'`, line 89) (2) | **W2** overlay `configs/overlays/route-a-generation.example.yaml` is a fragment (no `generation_pipeline.enabled`, no `claude.escalation.roles`); the two repo-wide config sweeps do not skip it (W2 taught only `test_claude_arm_config.py` and `test_route_a_config.py`). | skip that fragment name in both sweeps, as the arm and verifier fragments are |
| F4 | P2 | `test_auto_reference_reader_inventory.py`: `test_every_byte_return_and_transport_path_goes_through_the_release_gate`, `test_every_producer_reference_is_inventoried` and 12 `test_an_added_producer_reference_or_redirected_transport_changes_the_inventory[...]` (14) | **W1** new `concept_pool_client.py:121` (`pool` calls its own `_read`, an HTTP response to bounded bytes, `:130`): the same name collision the pinned inventory already records for `concept_retrieval_client.py`; the module imports no reference access. Probe diff: gate sites and producer references each gain exactly `('concept_pool_client.py', 'pool', '_read')`, nothing removed. | add that row (count 1) with the same comment to `GATE_EXPECTED` (line 57) and `PRODUCER_EXPECTED` (line 125) |
| F5 | P3 (expected flake) | `test_support_preview_attempt2.py::test_real_route_timeout_rewrite_reaches_real_composer_without_sam[True-0.8-interaction-gemini]` and `[...-images]` (2) | `ValueError: support assembly SAM timeout is invalid` under three parallel parts; the SAM3 timing flake of the brief. Both pass alone (rerun above). | none |

Total 21 failed = F1 2 + F2 1 + F3 2 + F4 14 + F5 2. After F1-F4 the expected residual red is the F5 flake only. F1 is the only one that changes behaviour (a profile-load defect); F2-F4 are test pins.

No P0/P1 found. Cross-branch QA found no integration defect (next section).

## Fix round 1 (PM-authorized: fix F1-F4, one round, smallest correct change, fix the class)

| Finding | Fix (file:line) | Class sweep |
|---|---|---|
| F1 | `src/image_correction/config.py:6402-6408`: `min([...])` over one list (api deadline + optional concept-retrieval and pool deadlines). Regression: `tests/unit/test_config_r1_edges.py` `test_embedding_retries_without_any_concept_route_are_judged_against_the_api_deadline` (retries 1 loads, 2 is refused, both routes null asserted); the two originally red tests cover it too, and `test_concept_pool_config.py::test_embedding_retries_must_fit_the_pool_deadline` covers the pool-route branch. | Every `min(`/`max(` added by the batch in `config.py`, `preflight_check.py` and the new `concept_pool_*`, `concept_selection_*`, `generation_concept_selection.py`, `route_a_evidence.py` (diff `-U0` plus a grep of each new file): the only lone-argument call is the fixed one; `max(by_keyword, ledger)` (two ints) and `max(<generator>)` in `concept_pool_scoring.py:99` are valid. The `*([] if x is None else [...])` idiom exists only at that site. |
| F4 | `tests/unit/test_auto_reference_reader_inventory.py` `GATE_EXPECTED` (line 66) and `PRODUCER_EXPECTED` (line ~137): row `("concept_pool_client.py", "pool", "_read"): 1` with a comment, like the `concept_retrieval_client.py` row. First checked that the read is bounded, so no row hides an unbounded parse: `_read` -> `_read_bounded(response, max_response_bytes)` (declared and streamed byte limits, empty refused) and `_parse` -> `loads_bounded(..., max_depth=MAX_REQUEST_JSON_DEPTH)`; the module's parse sites are already rows of `tests/fixtures/r3_depth_inventory.json` (lines 505, 515), which I did not touch. | The probe diff showed exactly this one added row in each of the two counters and nothing removed. |
| F2 | `tests/unit/test_claude_count_route.py` oracle: `concept_select_primary` added to `roles` and to `own` (`primary_vlm_route`). | The property samples `CLAUDE_ESCALATION_CALL_ROLES`, so a future role fails it the same way; the other tests that name the arm roles (`test_claude_arm_labels`, `test_generation_verifier_select`, `test_route_a_ledger`) passed in the full run. |
| F3 | `tests/unit/test_generation_registry.py` (`ROUTE_A_OVERLAY`, the sweep at ~855) and `tests/unit/test_merged_vlm_escalation_config.py` (`ROUTE_A_OVERLAY`, the sweep at ~85): an exact-path branch for `configs/overlays/route-a-generation.example.yaml` that asserts the fragment's shape (no `generation_pipeline.enabled` key; `claude.escalation` holds only `budget`) and continues. Every other file is judged as before. | The other repo-wide sweeps over `configs/**/*.yaml` passed in the full run (`test_claude_arm_config.py` already had its own fragment branch). |

Re-run once on the final bytes (`test_slot -n 2`): the 7 files that held the 21 failures (`test_config_r1_edges`, `test_knowledge_runtime`, `test_claude_count_route`, `test_generation_registry`, `test_merged_vlm_escalation_config`, `test_auto_reference_reader_inventory`, `test_support_preview_attempt2`) plus the focused suites of the touched areas (`test_concept_pool_config`, `test_route_a_config`, `test_claude_arm_config`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_auto_reference_off_golden`, `test_json_depth`, `test_knowledge_concept_pool_composition`): `933 passed, 1 skipped, 2 warnings in 313.24s (0:05:13)`, 0 failed (F5 passed alone as before). Then `ruff check` (`All checks passed!`) and `ruff format --check` (`6 files already formatted`) and `flake8` (no output) on the 6 changed files after two comment lines were shortened to 100 columns (comment-only edits, tests not rerun), `python -m mypy` (`Success: no issues found in 395 source files`, run before those two comment edits) and `eol_check.py` (clean). Not rerun: the full suite (the result above stands for every untouched file); mutants (the only source change is the one-line `min` shape, killed by the new test as it was red before the fix).

`config.py` is hashed into the manifests of the requalification list; this fix is one more change to it before that rerun.

## Cross-branch QA

| Check | Result |
|---|---|
| W1/W2 contract | Same field names and digest: the W2 stage builds `ConceptPoolRequest(contract_version=CONCEPT_POOL_CONTRACT_VERSION, job_id, text=keyword.query)` from W1's contract module; `build_retrieval_request` sets `AutoBundleRequest.request_version = auto-bundle-request-v3` and per keyword `concept_id` + `pool_sha256` (the pool response's digest), both or neither (W1 validator). The service binds `job_id` and `sha256(normalized keyword text)`; both sides use `normalize_ingress_text`, and the bundle uses the same job id as the pool call. **Refusals:** the service can refuse a v3 keyword with `concept_binding_unknown`, `concept_binding_mismatch`, `concept_binding_stale`, `concept_not_in_pool`, `concept_assets_not_indexed` (409) and `concept_pool_disabled` (503) (`knowledge_production.py:1601-1661`, `knowledge_auto_bundles.py` `resolve_keyword`); `ROUTE_A_BINDING_REFUSALS` (`generation_retrieval.py:113`) holds exactly these six (pinned by `test_route_a_retrieval.py`, green). The service's 500 codes `auto_bundle_concept_unexpected`/`_unbound` are defects, not refusals, and correctly not in the set. |
| Preflight vs writers | `test_r3_e2e_preflight_route_a.py` builds every block with `ConceptSelectionJobRecord.as_record()` (W2 writer) and asserts `direct(record.as_record()) == "pass"` (line 321); `test_r3_e2e_preflight.py:807,1706` uses `VerifierJobRecord.as_record()` (T3 writer). Both files green in the shards. |
| Overlays vs `configs/dev.yaml` | Probe `.tmp/qa/probe_overlays.py` (through the slot): the stack `dev.yaml` + merged-concepts + haiku arm + haiku verifier + `route-a-generation` validates with `prompt_id concept_select_guard_pc_r1`, `pick_relations ('same',)`; the same stack with `prompt_id concept_select_harness_v01`, its digest and `pick_relations []` validates. The knowledge overlay `concept-pool-route-a` validates on the knowledge profile in `test_concept_pool_config.py` (green). |
| IPv6 helper | `canonical_ip_host` has 4 callers (`config.py:3776,7609`, `qwen_client.py:1991`, `wp8_evaluation.py:774`). Sweep of `src` and `scripts` for `.compressed` and `str(...Address)`: none in W1/W2/preflight files (`concept_pool_*`, `concept_selection_*`, `generation_concept_selection.py`, `route_a_evidence.py`, `knowledge_*`, `preflight_check.py`): none parses a URL or renders an IP host. Remaining `str(IPv6Address)` uses are outside the batch and not URL hosts (`vast_host.py:3046,3050` port-table addresses; `collect_references.py:2100` a resolved socket address). `knowledge_server.py:158` only tests `is_loopback`. |

## Requalification list (listed only, nothing requalified)

Changed `src` files in the batch (31): `claude_call_ledger`, `claude_settings`, `concept_pool_{binding,client,contracts,scoring,service}`, `concept_selection_{prompts,schema}`, `config`, `flux2_private_http`, `gemini_reference_smoke`, `generation_{concept_selection,pipeline,pipeline_runtime,references,retrieval}`, `images_edit_served_evidence`, `knowledge_{api,auto_bundles,production,runtime,server,service_identity}`, `merged_concept_evidence`, `merged_vlm_{generation,references}`, `qwen21_qualification`, `qwen_client`, `route_a_evidence`, `wp8_evaluation` (`references.py` is NOT changed, although many manifests hold it). Scan: `.tmp/qa/requal.py` (scratch, removed). Manifests that hold a changed file:

| Manifest | Changed files it holds |
|---|---|
| `tasks/R3_A3_A5_EVIDENCE.json` | `config.py` |
| `tasks/R3_A3_A6A_EVIDENCE.json` | `config.py`, `qwen_client.py`, `qwen21_qualification.py`, `flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py` |
| `tasks/reports/r3-integration/source-hash-scopes.json` | 13 changed files incl. `config.py`, `qwen_client.py`, `wp8_evaluation.py` (IPv6 list), `knowledge_*` (W1 list) |
| `tasks/reports/R3_A2_DIGEST_V2_SOURCE_HASHES.json`, `..._MUTANTS.json` | `config.py`, `knowledge_auto_bundles.py`, `knowledge_production.py` |
| `MANIFEST.json` | `config.py`, `qwen_client.py`, `knowledge_api.py`, `knowledge_runtime.py`, `knowledge_server.py` |
| W2's five source manifests: `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` (qwen-http), `flux2_private_http.IMPLEMENTATION_FILES` (flux-http), `gemini_reference_smoke.IMPLEMENTATION_FILES` (gemini-reference), `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` (served), `images_edit_served_evidence.CAPACITY_ONE_IMPLEMENTATION_FILES` (capacity-one) | 23 of the 31 changed files each (incl. `claude_*`, `concept_*`, `config.py`, `knowledge_*`, `route_a_evidence.py`, `generation_references.py`; not `generation_pipeline*`, `generation_retrieval.py`, `generation_concept_selection.py`) |
| W1 extra lists: `images_edit_served_evidence.GLOBAL_EDIT_IMPLEMENTATION_FILES`, `images_edit_qualification.IMPLEMENTATION_FILES`, `images_edit_capacity_one_qualification.IMPLEMENTATION_FILES`, `flux2_global_edit_qualification.IMPLEMENTATION_FILES`, `embedding_live_smoke._IMPLEMENTATION_FILES` (`config.py`, `knowledge_runtime.py` only) | closures of the files above |

`tasks/reports/*-command.json`, `commit-paths.json`, `candidate-files.json`, `overlap-files.json`, `test-selection.json` name the files as command or overlap logs, not closures (not listed). Every committed profile digest is unchanged, so only file digests move; reports bound to the old digests need a rerun before they are cited for the new code.

## Docs changed (decision 113, once)

`docs/knowledge-platform.md` (concept-pool route, request v3, binding record, six refusal codes, `canonical_ip_host` rule), `docs/retrieval.md` (route A section), `docs/generation-pipeline.md` (route-A stage section), `configs/README.md` (route-A keys, overlays, gate values), `prompts/README.md` (selection prompts row), `scripts/r3_e2e/README.md` (run preflight gate section), `docs/note/R3-route-a.md` (new) + `docs/note/README.md` index row, `docs/note/R3-haiku-primary-arm.md` (third arm role line), `implementation-notes.md` (batch entry). `AGENTS.md`/`CLAUDE.md` not edited (no rule changed; budgeted documents untouched, so `doc_budgets.json` is unaffected); `tasks/STATUS.md` and `tasks/DECISIONS_INDEX.md` left to the PM. Docs state the experimental label, the component FAIL and `not_run` live status; they promote nothing.

## Handoff

- **Current status:** merge verified; the 21 red tests (F1-F5) are green after Fix round 1 (F5 is the load flake); one source file changed in the fix round (`config.py`, F1), plus test pins and the docs; all uncommitted in the worktree.
- **What the next agent must do:** commit (the PM); the PM-side `tasks/` changes noted above are not mine. A fresh Ubuntu CI run is the canonical full-suite check of the fixed bytes.
- **What must not be repeated:** the full three-part suite (its result is above), the overlay probe, the contract cross-check and the IPv6 sweep.
- **Not run:** Windows+Ubuntu CI dispatch, CPython 3.12.11+, any live pool/Claude/GPU call, mutants (no behaviour code changed by me).
