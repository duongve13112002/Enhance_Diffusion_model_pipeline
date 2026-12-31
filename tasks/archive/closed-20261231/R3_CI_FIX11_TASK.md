> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX11: evidence hash scopes miss modules added by B4a/B4b and earlier concept work

R-261 (evidence binding); decisions 270/277. Worktree `.tmp/worktrees/r3-ci-fix11`, base `a5999d6b`. Configuration impact: None (artifact-bound evidence manifests).

## Current status

Done, uncommitted (the PM commits). `test_top_scope_equals_full_project_import_closure` passes for all five scopes.

## What was already done

- Reproduced at the base: 5 closure failures. Each scope was missing the same 10 modules, no extras. The brief expected 2 (B4a/B4b); 8 more concept/merged-VLM modules were also unhashed:
  `concept_decision`, `concept_mentions`, `generation_index_heads`, `generation_keyword_gate`, `generation_references`, `merged_concept_evidence`, `merged_vlm_contract`, `merged_vlm_references`, `region_replan` (B4b), `region_scope` (B4a).
- Added them (with `.py`) after `best_effort_edit.py` in the four manifests:
  `flux2_private_http.IMPLEMENTATION_FILES`, `gemini_reference_smoke.IMPLEMENTATION_FILES`, `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES`, `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`. `CAPACITY_ONE_IMPLEMENTATION_FILES` and `GLOBAL_EDIT_IMPLEMENTATION_FILES` inherit the served list.
- No change to the closure algorithm, the test, any pinned digest, fixture or `runs/` file. No digest or fixture needed updating (the 700 tests below pass unchanged).

## Checks

- Reproduction and closure diff: scratch script, then `missing [] extra []` for all five scopes.
- Pytest through `test_slot` (-n 2): `test_evidence_hash_scopes.py`, `test_flux2_private_http.py`, `test_gemini_reference_smoke.py`, `test_qwen21_qualification.py`, `test_images_edit_served_evidence.py`, `test_images_edit_capacity_one_qualification.py`, `test_images_edit_qualification.py`, `test_flux2_global_edit_qualification.py`: `700 passed, 3 skipped` (skips: Linux procfs, canonical-`.venv` interpreter in a worktree, absent ignored diagnostic runs). Not the full suite.
- On the four changed files: `ruff check` all passed; `ruff format --check` "4 files already formatted"; flake8 no findings; mypy "Success: no issues found in 4 source files".
- Mutants: `not_run` (list edits only; the closure test with its drop/add mutation tests is the guard).

## Evidence scopes whose source hash changed (re-qualify at the GPU round; the PM records it)

1. gemini-reference (`gemini_reference_smoke`)
2. flux-http (`flux2_private_http`)
3. qwen-http (`qwen21_qualification` HTTP scope)
4. served micro-batch (`images_edit_served_evidence`, `images_edit_qualification`)
5. capacity-one (`images_edit_capacity_one_qualification`)
6. flux2 global-edit (derived from the capacity-one list)

Base and service scopes (qwen-base, qwen-service, flux-base, flux-service, sdxl-*) are unchanged.

## What the next agent must do

PM: commit, record the re-qualification list above, let Ubuntu CI confirm.

## What must not be repeated

No full suite; do not touch `tests/unit/test_json_depth.py` or the depth inventory (B6). Do not rerun the 8-file pytest set on the same bytes.
