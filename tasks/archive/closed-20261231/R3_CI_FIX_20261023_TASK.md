> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX-20261023: root CI repair after the 470 and config-cleanup merges (R-265)

Role: implementer (Sonnet 5.5). Branch `r3-ci-fix-20261023`, base `f5a1eaf2`, uncommitted. Test and manifest repair; Configuration impact: None (no new or changed operational value; the only `src` edits add file names to existing evidence-scope tuples). CI run 39901940051, logs `.tmp/ci-logs/job-*.log` of the root checkout. The file `tasks/R3_CI_FIX_TASK.md` is the earlier attempt-1 record (tracked, run 38386948404); it is unchanged.

## Step 0 (decision 336, approved by the PM)

Unknowns: the group-1 failures probably share the PM's `pixel_change_threshold` cause; a digest change could hide an untraced key; scope manifests could need more than a module list. Question: does the brief's plan count as approved? Answered: yes. Plan: sweep, key-level digest diff, scope update, lint, cleanup.

## Steps

1. Group 1 `test_editor_placed_coordinator.py`: built on the `Doubles` pipeline the PM patched; green with the PM edits, no further edit. Sweep: every CI failure of the run is in the already patched files (`test_editor_placed_pipeline`, `_gate`, `_coordinator`, `test_composite_transforms`, `test_int_ceilings`); the other builders of `TechnicalVerificationRequest` or `pixel_change_threshold` (`test_technical_verifier`, `test_result_gate`, `test_correction_runtime`, `test_native_only_routes`, `test_preservation_*`, `test_sprint4_failure_contracts`) were green in CI and are untouched.
2. Digest `test_call_limit_null` (7 stacks): dumps of the resolved settings (same `STACKS` code, `PYTHONHASHSEED=0`) at `27ff73bd` (the commit that set the pins; it reproduces all seven pinned digests exactly) and at `f5a1eaf2`; key diff below. Re-pinned.
3. Digest `test_vlm_provider_neutral` (8 compositions): the merged digests moved by the same block. The test now deletes `generation_pipeline.output_size` (when the pipeline block exists) before it compares with `POST_R1_DIGESTS`; all eight reproduce, so the block is the only other key. Re-pinned `MERGED_DIGESTS`.
4. `test_flux2_generation_a2.py::test_no_listener_generation_identity_check[True]` is not a digest: the `output_size_fits_generators` validator (470) refuses the dev `pixel_budget` 1048576 against the test's 32x32 `policy()` request (`max_pixels` small). The test now sets `output_size.pixel_budget` to that request's `max_pixels`; the later refusal check ("selected policy") is reached again.
5. Evidence scopes: added `call_limits.py`, `language_tag.py`, `method_registry.py` (imported by `config.py` since the config-cleanup merge) to the four scope tuples `flux2_private_http.IMPLEMENTATION_FILES`, `gemini_reference_smoke.IMPLEMENTATION_FILES`, `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` (capacity-one and global-edit derive from it) and `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` (served, qwen-http, flux-http, gemini-reference, capacity-one top scopes). Added `generation_registry.py` (imported directly by `gemini_editor.py`) to `gemini_smoke._implementation_sha256`. No MANIFEST.json or depth-inventory regeneration was needed (their tests pass).
6. Lint and cleanup: see Checks.

## Round 2 (extra shards)

- `test_capacity_one_per_job`, `test_count_attestation` (6 cases): same `pixel_change_threshold` class; they build on `test_editor_placed_pipeline` doubles, so they pass with the PM edits and need no edit (run: 164 passed together with the third file).
- `test_no_hidden_profile_defaults[VisionSettings-max_image_bytes]`: `VisionSettings.max_image_bytes` still exists (470 did not touch it). Cause: the VLM image-transfer fit (decision 465, `config.py:1896` "image transfer bound cannot exceed the per-image byte budget") needs `max_image_bytes >= image_transfer.max_transfer_bytes`; dev sets both to 16777216, so the override 3145728 is refused. The override is now 20971520 (a non-default value above the bound), with a comment. The refusal test of the same table still passes (28 passed). Ruff check, format check and flake8 clean.
- PYTHONPATH: `.github/workflows/cpu-ci.yml` and `agent-workflow-ci.yml` set no `PYTHONPATH` (the job env has only `PIP_REQUIRE_VIRTUALENV` and `PYTHONNOUSERSITE`; the checkout is `pip install -e .`), and `tests/support/source_root.py` falls back to the checkout `src`. The two-entry failure is an environment-only local result (my `src;root` value in Git Bash); with one entry the test passes.
- Requalification caused by the scope additions: none beyond what the merges already forced. `config.py` is in all five scopes and changed by +1112/-591 lines between 56b41863 and f5a1eaf2 (config-cleanup), so every implementation hash below was already different; the additions only make the hash cover `config.py`'s new imports (and `gemini_editor`'s `generation_registry`). Routes whose pinned evidence embeds an affected hash (loaders compare `report.implementation_sha256` with the current hash: `qwen21_qualification.py:2407`, `flux2_private_http.py:919`, `gemini_reference_smoke.py:2281`, `gemini_smoke.py:634`):

| Hash | Evidence | Pinned in |
|---|---|---|
| `flux2_private_http.IMPLEMENTATION_FILES` | FLUX HTTP qualification `flux2-http-qualification.json` | `configs/dev.yaml:1314` (`flux2-klein` service) |
| `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` | Qwen HTTP qualification `qwen21-http-qualification.json` | `configs/dev.yaml:1346` (`qwen-image` service) |
| `images_edit_served_evidence` micro-batch / capacity-one / global-edit tuples | served Images Edit capability reports | `dev.yaml:286` (sdxl-images-edit), `:342` (flux-images-edit), `:403` (flux global edit, path `pending`), `:462`, `:524` (qwen), `:583` (qwen-2048) |
| `gemini_reference_smoke.IMPLEMENTATION_FILES` | Gemini reference-route smoke report | not pinned in a committed profile (bound into the capability evidence suffix at run time) |
| `gemini_smoke._implementation_sha256` | Gemini editor smoke report | not pinned in a committed profile |

  The base FLUX/Qwen/SDXL capability and service-concurrency reports (`dev.yaml:719-722, 910-913, 1106-1109`) use other hash functions (`flux2_smoke`, `qwen21_qualification` base/service files, `editor_smoke`); the `config.py` change stales those too, independent of this repair. Whether each pinned route is actually refused at load or only reported stale is not tested here (not_run: no profile load against real evidence in this task).

## Digest cause table (every changed key traced)

| Key (all 7 stacks of `test_call_limit_null`; all 8 VLM compositions) | Old | New | Decision |
|---|---|---|---|
| `generation_pipeline.output_size.policy` | absent | `first_reference` | 470 (467), `docs/note/R3-gen-size-ref.md` |
| `generation_pipeline.output_size.pixel_budget` | absent | 1048576 | 470 |
| `generation_pipeline.output_size.max_aspect_error` | absent | 0.005 | 470 (tolerance reproduces the approved 1328x784 and 2240x448) |
| `generation_pipeline.output_size.aspect_clamp.enabled/min/max` | absent | false / "1:2" / "2:1" | 470 (clamp option default off) |

No other key was added, removed or changed in any stack: no 465 key (already in the old pins), no A4 field, no ledger limit. Run-439 overlays (stack `439`, composition `dev+base439`): changed only by the six `output_size` keys, which come from `configs/dev.yaml`; the overlays themselves resolve to the same values as before (decision 472: one requal for 439, none beyond it). Untraced keys: none.

New pins (`test_call_limit_null`, old to new prefix): 412 `8d224dd9`->`75cb9d66`, 429 `61c985ea`->`f616cd50`, 439 `271af17a`->`5c4d4f04`, 451 `a7e0e721`->`42c8da51`, claude-escalation `95cc5922`->`951a263e`, dev `8606cc76`->`fce80b5b`, linux-h200 `811f9ec2`->`d690e8d2`.

## Checks

Environment: canonical `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` = worktree `src` (a two-entry `src;root` value made `test_severity_of_the_four_previously_unhashed_qwen_http_modules_part_one` fail locally because its child asserts `PYTHONPATH` is the src dir; with the single entry it passes), `ANTHROPIC_BASE_URL` unset, `-n 2` through the slot limiter.

| Check | Result |
|---|---|
| Group 1 + composite: `test_editor_placed_coordinator/_pipeline/_gate`, `test_composite_transforms` | 106 passed |
| `test_flux2_generation_a2`, `test_call_limit_null`, `test_vlm_provider_neutral` | 738 passed |
| Scopes and neighbours: `test_evidence_hash_scopes`, `test_flux2_private_http`, `test_gemini_reference_smoke`, `test_images_edit_served_evidence`, `test_images_edit_capacity_one_qualification`, `test_images_edit_qualification`, `test_qwen21_qualification`, `test_flux2_global_edit_qualification`, `test_gemini_smoke` | 763 passed, 3 skipped |
| Other users of the edited scope tuples, bound scan, depth inventory, `test_int_ceilings`, `test_generation_output_size` | 1641 passed, 11 skipped, 1 warning |
| `ruff check` on the 12 changed `.py` files | `All checks passed!` |
| `ruff format --check` on the same | `12 files already formatted` |
| `flake8` on the same | exit 0, no output |

`not_run`: mutants (test and manifest repair only; no behaviour change); mypy (not requested; the `src` edits add string literals to tuples); the broad suite (forbidden); the shards still running at brief time (the PM sends them).

## Configuration audit

Configuration impact: None. Retained literals in the changed path: the added file names are `artifact-bound` (evidence scope membership); the re-pinned digests are `test-only`; `pixel_budget = request max_pixels` in the flux test is `test-only`. No operational value was added, so no override or refusal row applies; the existing `output_size` refusal tests (`test_generation_output_size.py`) passed.

## Handoff

- **Current status:** groups 1, 2 and 3 fixed; uncommitted; nothing running; scratch removed.
- **What was already done:** this file; the PM's four test edits kept.
- **What the next agent must do:** the PM commits and runs CI; send me any new shard failures.
- **What must not be repeated:** the key diff and the scope closure derivation.
