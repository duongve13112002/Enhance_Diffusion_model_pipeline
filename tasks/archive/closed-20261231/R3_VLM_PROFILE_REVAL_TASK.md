> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VLM-PROFILE-REVAL task

Decisions 336, 315, 130. Requirement R-261 (evidence reproducibility). Worktree `r3-vlm-profile-reval`, branch `r3-vlm-profile-reval-20261022` from `r3-batch-20261011` `c1ac47f7`. Not committed.

## Step 0 (approved by the PM)

- Defect: a JSON dump of a standalone profile (`role_settings` path: `json.dumps(runtime_settings_profile_payload(...))`) fails revalidation with `<kind> service profile declares unrelated sections: ['execution']`.
- Root cause: `RuntimeSettings._is_unset_section` (`config.py`) compared a dumped section with the default and its python-mode dump only. `ExecutionSettings.gpu_ids` is a tuple in python mode and a list in JSON, so the inert placeholder no longer read as unset.
- Sweep: `execution` is the only `RuntimeSettings` field with a model default, so the only affected field. 7 of 8 kinds fail (sam3, editor, vlm, knowledge, embedding, dino, ocr); `correction` and full single-host profiles round-trip. No strict tuple validation failed elsewhere.
- Fix layer: the validator accepts the JSON-mode default dump too. Rejected: python-mode dump in `role_settings` (`json.dumps` cannot encode paths or enums).
- Research required before code: None. Project-owned validator, no external API; pydantic `model_dump(mode=...)` behaviour is checked by the tests.

### Configuration impact

None for operational values: no new field, default, profile key or literal. The change widens only which serialisation of the already-declared inert `execution` placeholder counts as unset in a standalone profile. A non-default `execution` section is still refused.

## Completion report

- **Work completed:** one-expression fix in `src/image_correction/config.py` (`_is_unset_section` also accepts `default.model_dump(mode="json")`); new `tests/unit/test_profile_json_roundtrip.py` (94 tests).
- **Result and evidence:**
  - Before the fix, 27 of 52 sweep cases failed (all 7 non-correction kinds).
  - After the fix, 94 passed.
  - Related config tests: `test_config.py`, `test_embedding_gemma2_config.py`, `test_merged_vlm_config.py`, `test_signals_config.py`, `test_vlm_diagnostic_config.py` = 531 passed (run before the last test-file edits; the code under test did not change).
  - `ruff check` and `ruff format --check` on both files: `All checks passed!` / `2 files already formatted`.
  - `mypy src/image_correction/config.py tests/unit/test_profile_json_roundtrip.py`: `Success: no issues found in 2 source files`.
- **Important changes and reasons:** a profile dumped to JSON now revalidates for every kind, so `role_settings` can re-derive a standalone VLM profile without the harness-only workaround.
- **Problems, risks and remaining work:**
  - `_load_vlm_profile` in `scripts/retrieval_eval/concept_route_cli.py` (r3-batch1-merge; the brief named `concept_route_claude.py`) is unchanged; the PM schedules its removal after batch 1 lands.
  - Requalification: none of the 26 manifests under the main checkout's `runs/` that list `src/image_correction/config.py` carry the pre-change hash `f3413c04…`, so none becomes newly stale. Future manifests bind the new hash. `runs/` inside other worktrees was not checked.

### Tests

- `test_every_standalone_profile_kind_has_a_committed_profile`: every `SERVICE_PROFILE_KINDS` entry has a committed profile.
- Sweep: JSON dump of every committed profile (all kinds plus full profiles) revalidates to equal settings.
- Python-mode dump of one profile per standalone kind revalidates to equal settings.
- Refusal: one profile per standalone kind with `execution` changed in JSON form (`gpu_ids` [1], `gpu_ids` [0, 1], `max_gpu_workers` 2, `allow_warm_pool` true) and in python form (`gpu_ids` (1,)) is refused.

### Mutants (scratch copy under `.tmp/r3-vlm-profile-reval/mut`, focused file only, 2 workers)

| Mutant | Result |
|---|---|
| M1 drop the JSON branch (the original defect) | killed, 27 failed |
| M2 accept any dict as unset | killed, 35 failed |
| M3 ignore `gpu_ids` in the comparison (the PM's changed-`gpu_ids` case) | killed, 21 failed |
| M4 drop the python-mode branch | killed, 7 failed |
| M5 invert the JSON comparison | killed, 62 failed |

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Does the JSON dump differ from the python dump for `execution`? | `config.py` `ExecutionSettings.gpu_ids: tuple[int, ...]`; the repro test | raw | Tuple in python mode, list in JSON mode; `==` between them is false | experiment |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Standalone `execution` placeholder (gpu_ids (0,), workers 1, concurrency 1, rounds 1, extra VLM calls 1, `unload_when_idle`, grace 0, no warm pool) | unchanged: `_standalone_execution_placeholder`, `restrict_standalone_sections` | unchanged; the unset check now also accepts the JSON form of the same placeholder | all committed `service_profile` profiles of the 7 standalone kinds | override: a non-default `execution` is a declared section and is refused (4 JSON changes, 1 python change, per kind); no new configurable value | protocol-bound (existing, documented at the factory) |

No literal was added; the new expression introduces no constant.

## not_run

- Full suite: not run (worktrees never run it; the Ubuntu CI of the push is canonical).
- Windows/Ubuntu matrix, GPU, network and paid calls: not run, not needed for a CPU config-validation fix.
- Mutants beyond the 5 above, Hypothesis property tests: not run; the invariant (JSON dump of any committed profile revalidates, a changed `execution` is refused) is covered by the parametrized sweep.
- Re-run of the 531 related tests after the final test-file formatting: not run; only the new test file changed since.
- Search for `src/image_correction/config.py` hashes in `runs/` of other worktrees: not run.

## Handoff

- **Current status:** fix and tests done in the worktree, uncommitted. Scratch under `.tmp/r3-vlm-profile-reval/` removed.
- **What was already done:** Step 0, fix, 94 tests, ruff, mypy, 5 mutants, related config tests.
- **What the next agent must do:** the PM reviews and commits; after batch 1 lands, schedule removal of `_load_vlm_profile`'s YAML workaround.
- **What must not be repeated:** the repro, the sweep and the mutants.
