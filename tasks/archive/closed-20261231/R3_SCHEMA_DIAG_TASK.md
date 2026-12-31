> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-SCHEMA-DIAG: say why a Haiku plan fails the schema (decision 551)

Kind: feature. R-IDs: R-261 (intent first; unverifiable results never pass), R-236 (labelled, budgeted Claude path). Decisions: 545 (demo Haiku window), 547 (schema codes), 551 (this task).

## User words

- "Ok vậy option A nha" on board question `q-20261031-demo2-edit6`, whose option A read: a scout/fix makes the schema error codes specific and adds a config switch that saves the failing response under `runs/`, then one demo-2 rerun with at most 2 Haiku calls.

## Evidence (live, demo 2 edit6, 2026-10-31 11:13)

- Haiku 5.5 answered (`stop_reason` end_turn, 4171 output tokens; `runs/claude-provider/evidence/claude-081c705f….json`, response_sha256 `dcf9afce…`), yet planning ended `schema_failure`: category `payload_validation`, location `requirements.item`, code `other_validation`. The repair call hit `deadline_exceeded` (30 s step; `runs/claude-provider/evidence/claude-28fa82b6….json`). Planning evidence: `runs/corrections/*edit6*/planning_evidence-7b573600….blob`. No raw response was kept, so the real Pydantic error type is unknown.
- `src/image_correction/planner_schema_diagnostics.py::_fixed_error_code` maps every unlisted error type to `other_validation`; the item-level validators of `RequirementPlannerPayload` (`src/image_correction/requirement_ledger.py`) raise types it does not list.

## Scope

1. **Specific fixed codes.** Every error type that a `RequirementPlannerPayload` validator (item or root, field or model validator, custom `PydanticCustomError` or `ValueError`) can raise maps to its own fixed code in `PlannerSchemaCode`; `other_validation` stays only for truly unknown future types. Same classifier on the local planner, the Claude planner client and the merged-VLM plan paths. Codes stay fixed labels: never input text, messages or values.
2. **Saved failing response (configuration switch, off in every committed profile).** When on, a planner or merged-VLM reply that fails the schema is written once, project-local under a validated `runs/` subdirectory (containment checked after resolving links), with its sha256, provider, model, call id and classification; never credentials, headers or request keys; bounded size; no write when off. Required profile key (missing refused, invalid refused), `false` in every committed profile; the PM sets it `true` only in the local demo profile.
3. **Offline replay.** A CLI (under `scripts/` or `tools/`) that reads one saved response and runs it through the same parse + `RequirementPlannerPayload` validation + classifier, printing the fixed codes and the Pydantic error types and locations (not values). No network, no model.
4. Tests: a mapping test per validator type (table-driven, so a new validator without a code fails), a property test that the classifier never returns input text, switch on/off/missing/invalid tests, path-containment refusal, replay CLI test on a synthetic fixture.

## Out of scope

- No prompt or schema loosening, no change to the 30 s step deadline, no deadline or retry change, no rerun (the PM runs demo 2 after the merge). No paid calls, no GPU, no network.

## Notes for the PM

- If a changed file is FLUX-scoped or digest-pinned, say so in Step 0: the merge then needs a FLUX requal before demo 2.

## Step 0

Read-only so far (source inspection; no probe run yet). Evidence files not opened.

### 1. Unknowns and failure modes

- **Likely root cause of the live code.** `requirements.item` + `other_validation` = a Pydantic `value_error` at loc `("requirements", N)`. The only validator raising it there is `PlannerRequirementItem.only_a_negative_item_is_flagged` (`requested_edit` true on a non-negative item). Inference from source, not proven; the saved reply will prove it.
- **Why `other_validation`.** Three payload validators raise plain `ValueError` (Pydantic type `value_error`), and `_fixed_error_code` has no branch for it. Other unmapped types: root `model_type`, `non_visual.N` `model_type`, `clarification` `model_type`, `string_unicode` (lone surrogate; to be verified by a probe after the go).
- **Repair prompt.** `render_requirement_planner_prompt` copies `schema_error_codes` into `schema_validation_codes` in the repair user text. New codes change that list on a repair call (a data change, system text unchanged). Binding codes are prefixed `planner_` there; I would keep that rule and add none for the new ones.
- **Privacy.** N021 records that a raw-capture writer was removed after privacy QA (P1 Windows DACL, path swap, crash parts). This task brings raw text back by user decision (551), so the writer must reuse the existing `PathResolver.resolve(..., approved_directories={"runs"})` plus `open("xb")` pattern of the Claude evidence and thinking files, never a new path scheme. The saved text is model output about the user's prompt: `runs/` must stay Git-ignored (to verify).
- **Raw text reaches the writer.** Claude path: only inside `ClaudeStageClient` (the exception carries a hash only). Local path: `requirement_planner.py` holds `completion.content`. Merged path: the reply text must reach the merged service.
- **Digest pins.** Adding a key to a committed profile changes the pinned profile digests (suites below).

### 2. Questions (ranked)

1. **Switch shape and home.** Proposed: `requirement_planner.schema_failure_capture: {enabled: bool, directory: str}` (required, no defaults). Directory validated under `runs/` (default value in profiles `./runs/planner-schema-failures`). No size key: the saved bytes are already capped by the path's own `max_response_bytes` (a longer reply is refused before parsing). Claude client reaches it through its constructor from the planner settings. Alternative: one bool only with a source-constant directory (contradicts section 5). Which?
2. **Typed errors in `requirement_ledger.py`.** Proposed: turn the three plain `ValueError`s of the payload models (blank item excerpt, requested-edit flag, clarification question) into `PydanticCustomError` with the same messages and conditions and stable types, as earlier tasks did for the binding checks. Alternative: classify by location only (no ledger change, but a second `value_error` at the same location would be mislabeled). OK to touch `requirement_ledger.py`?
3. **Saved-reply scope.** Save on every schema failure of an attempt, including the repair attempt (up to 2 files per job). Each file is `<call or response sha>.json`, `xb` (never overwritten). OK?
4. **Replay CLI home.** `scripts/replay_planner_schema_failure.py`, reads one saved JSON, prints codes plus Pydantic error type and location (no values). OK?

### 3. Validator error types of `RequirementPlannerPayload` and proposed codes

Existing, kept: `missing`→`field_missing`; `extra_forbidden`→`field_extra`; field types (`bool_type enum greater_than_equal int_type literal_error string_pattern_mismatch string_too_long string_too_short string_type too_long tuple_type`)→`field_invalid`; `model_type` at `requirements.N`→`item_non_object`; `planner_binding_version/duplicate/self/range/cycle/kind/target_kind/segment`→`binding_*`.

New (each its own code, fixed label):

| Pydantic type / location | Source | Proposed code |
|---|---|---|
| `model_type` at root | non-object payload | `root_non_object` |
| `model_type` at `non_visual.N` | `PlannerNonVisualItem` | `non_visual_item_non_object` |
| `model_type` at `clarification` | `PlannerClarification` | `clarification_non_object` |
| `planner_excerpt_blank` (was `value_error`) at `requirements.N.excerpt` | `excerpt_is_not_blank` | `excerpt_blank` |
| `planner_item_flag` (was `value_error`) at `requirements.N` | `only_a_negative_item_is_flagged` | `requested_edit_not_negative` |
| `planner_clarification_question` (was `value_error`) at `clarification.question` | `question_is_one_visible_line` | `clarification_question_invalid` |
| `string_unicode` (lone surrogate, to verify) | str fields | `string_not_unicode` |
| any other type | future | `other_validation` |

`PlannerSchemaCode` (in `requirement_ledger.py`) gains 7 literals. The legacy `_ROOT_CODES` entries for removed validators stay untouched (old evidence).

### 4. Plan and finish line

Steps: (a) new module `planner_failure_capture.py` (settings model, safe writer, saved-record schema) + 7 codes + typed errors + classifier branches; (b) settings in `config.py` and the Claude/merged/local wiring; (c) key in every committed profile (`false`, directory), (d) replay CLI; (e) tests; (f) docs at acceptance (REQUIREMENT_PLANNER.md code list, N021 note, configs README).
Finish line: table-driven test fails if a validator/`PydanticCustomError` type of the 4 payload models lacks a code (introspects `__pydantic_decorators__` + AST of raised types); Hypothesis test: classifier output is only fixed labels for any input string; switch on/off/missing/invalid, directory outside `runs/` and link refused, no write when off, exactly one file per failure (on), no credential/header in the record; replay CLI on a synthetic fixture prints the expected codes; the named test sets pass once; Ruff/mypy once; 3-8 mutants.

### 5. Configuration impact

| Item | Name / location | Validation | Refusal tests | Override test |
|---|---|---|---|---|
| Switch | `requirement_planner.schema_failure_capture.enabled` (StrictBool, required) | schema, no default | missing, `"yes"`, `null` refused | `true` writes one file; `false` none |
| Directory | `requirement_planner.schema_failure_capture.directory` (required) | must resolve under `runs/`, links resolved | `../x`, absolute outside, junction/symlink escape refused | non-default subdir used |
| Size bound | none new: reuses `max_response_bytes` (classified `configurable`, existing) | n/a | n/a | reply over the cap writes nothing |
| Profile files | every committed profile with a `requirement_planner` block: `dev.yaml`, `linux-h200.yaml`, `configs/**/*.example.yaml` that carry it (about 24 files), `false` | `test_config_key_effect` | missing key refused | PM sets `true` locally |

Not a config value: file name (`<response_sha256>.json`), record schema version (`artifact-bound`), saved-record fields (`protocol-bound`).

### Steps (after the PM go; answers 1-4 accepted)

- S1 done: `requirement_ledger.py` (+7 `PlannerSchemaCode`, `PlannerCaptureLabel`, 3 typed `PydanticCustomError`s, optional `schema_failure_capture` on `PlannerAttemptEvidence`); `planner_schema_diagnostics.py` (`_CUSTOM_CODES`, `PLANNER_PAYLOAD_ERROR_CODES`, `planner_error_details`, `change_kind`/`requested_edit` added to `_SAFE_FIELDS`). A scratch probe confirmed `string_unicode` for a lone surrogate and all new codes.
- S2 done: `planner_failure_capture.py` (writer, `xb`, `ProjectPaths.resolve` pattern, never raises), `config.py` `PlannerSchemaFailureCaptureSettings`; wiring in `claude_client.py` (ValidationError branch, planner role), `requirement_planner.py` (local), `merged_vlm_service.py` `_accept` (merged; `MergedTransportReply.call_id`), `claude_runtime.py` / `requirement_runtime.py` (built from the profile), `ClaudeStageRequest.attempt`. Module added to the 4 source lists. Key added to 21 committed profiles (the 2 overlays are partial merges, not edited).
- S3 done: `planner_failure_replay.py` + `scripts/replay_planner_schema_failure.py`.
- Limit to report: the Claude path saves only payload-validation (`ValidationError`) failures; JSON-structure or prose replies are not saved there (the credential-in-escapes check shares that branch, so they stay unsaved by design).
- S4 done: `tests/unit/test_planner_schema_codes.py` (29-row table, validator introspection, Hypothesis never-input-text, evidence label), `tests/unit/test_planner_failure_capture.py` (switch, writer, Claude client via `FakeClient`, local, merged, replay CLI); docs (REQUIREMENT_PLANNER, N021, configs README).
- `runs/` is Git-ignored (`.gitignore:34: runs/`).

### Checks (each run once on these bytes)

- Sweep: every test file mentioning `configs/`, `requirement_planner`, `claude_client`, `merged_vlm`, the changed runtime modules, plus the two new files (469 files, `test_slot.py`, `-n 2`): **33,969 passed, 95 skipped, 49 failed, 4 collection errors** in 58 min. The 49 failures were all digest pins moved by the new leaf (attest_listing 3, auto_reference_off_golden 11, call_limit_null 18, object_fit_config 9, vlm_provider_neutral 8); the 4 errors are `tests/fixtures/precision_*_probe.py`, which my file list picked up (fixtures, not tests). After the fixes below, the named suites (`test_object_fit_config`, `test_call_limit_null`, `test_vlm_provider_neutral`, `test_auto_reference_off_golden`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_attest_listing_paths`, `test_planner_failure_capture`) were rerun: 1,113 passed and then `test_json_depth` + capture 187 passed after the inventory row. Not rerun: the rest of the sweep (unchanged code).
- Pin repairs (convention of the suites): the 9 profile pins of `test_auto_reference_off_golden` / `test_object_fit_config` and the 8 composition pins of `test_vlm_provider_neutral` are re-pinned; the proof is computed, not assumed: deleting `requirement_planner.schema_failure_capture` from each resolved identity payload reproduces all 17 previous pins (new test `test_the_schema_failure_capture_leaf_alone_moved_the_pinned_digest`, `CAPTURE_LEAF_PREVIOUS`). `test_call_limit_null` stack pins (and the attest-list proof) exclude the leaf from the dump instead (`_CAPTURE_LEAF`), so those 9 stack pins and the three-way proof are unchanged; the leaf itself is pinned per profile by `test_every_committed_profile_declares_the_switch_off`. Also: `planner_failure_replay` added to `REVIEWED_UNREACHABLE` (`tests/support/config_effect_allowlist.py`), and a `BOUNDED` row for `load_saved_reply` in `tests/fixtures/r3_depth_inventory.json` (the replay reads with `loads_bounded`).
- Ruff check: `All checks passed!`. `ruff format --check`: `27 files already formatted`. mypy (project scope `src/image_correction`): `Success: no issues found in 453 source files`. Tests are outside the mypy scope (not run on them).
- Mutants (scratch copy, focused tests, `-n 2`; the first pass was invalid because the copy loaded the worktree `src`, fixed by copying `pyproject.toml` and asserting import origin): 8/8 killed — item-flag code swap, `xb`→`wb`, inclusive size bound, Claude role check dropped, `..` allowed in the directory, replay digest check off, merged too-large still saved, `string_unicode` unmapped. Two survived on the first sound run (`..` mutation hit another validator; the too-large merged case had no test) and led to the new `test_a_merged_reply_over_the_bound_is_not_saved_or_labelled` plus a sharper mutant; both then killed.
- `not_run`: GPU, network, paid calls, live Claude/Qwen replies (no reply was saved or read), Windows+Ubuntu CI, mypy on tests, the FLUX requalification (needed before demo 2: the four source lists changed).
- QA R1 fix round (3 P3, no profile change): (1) `docs/note/README.md` N021 row and N021 status/section now say decision 551 partly reverses the 2026-09 rollback and list the accepted residual risks (inherited ACL, resolve-to-open race, non-atomic write); (2) `planner_failure_capture._write` now bounds the encoded ASCII record (`len(_record) > max_bytes` -> `too_large`), documented in REQUIREMENT_PLANNER, configs README and N021, tests `test_the_bound_is_on_the_saved_record_not_the_reply_text` and the reworked inclusive-bound test; (3) `test_the_classifier_never_returns_nested_input_text` generates item, non-visual and clarification field names plus PRIVATE keys and values. Checks (once): `test_planner_schema_codes`, `test_planner_failure_capture`, `test_json_depth`, `test_evidence_hash_scopes`, `test_planner_schema_diagnostics` 339 passed; Claude client, merged service, requirement planner, planner binding and runtime tests 305 passed. Ruff check clean; `ruff format --check`: `3 files already formatted` on the three changed Python files; mypy `src/image_correction`: `Success: no issues found in 453 source files`. Mutants on the changed line: `>`→`>=` and the old reply-text check, both killed. Not run (no profile change): configs sweep, `test_config_key_effect`, the four digest-pin suites.
- Residual: the cause of the live `other_validation` is unproven until a reply is saved (hypothesis: `planner_item_flag`). The Claude client saves only a payload-validation failure, not a non-JSON or credential-escape reply.

### Configuration audit (decision 551)

| Item | Where | Validation | Example/profile | Override test | Refusal test | Class |
|---|---|---|---|---|---|---|
| Switch | `requirement_planner.schema_failure_capture.enabled` | `StrictBool`, required | 21 committed profiles `false` | `test_the_switch_can_be_turned_on_with_another_directory`, writer tests | `test_a_missing_or_invalid_switch_is_refused` | configurable |
| Directory | `...schema_failure_capture.directory` | relative `runs/<sub>`, no `..`/`:`; resolved with links at the write | `./runs/planner-schema-failures` | same test (non-default dir) | `test_a_directory_outside_runs_is_refused` (10 forms), link escape test | configurable, `runs/`-bound (safety) |
| Size bound | reuses each path's `max_response_bytes` | existing | existing | `test_an_oversized_or_mislabelled_reply_writes_nothing` (inclusive bound) | same | configurable (existing) |
| Profiles | 21 committed full profiles | `test_every_committed_profile_declares_the_switch_off` | `false` | n/a | missing key refused (`RequirementPlannerSettings`) | configurable |
| File name `<sha>.json`, `CAPTURE_SCHEMA_VERSION` | `planner_failure_capture.py` | digest re-checked at write and replay | n/a | n/a | bad digest / schema tag refused | artifact-bound |
| `REPLAY_DETAIL_LIMIT=32`, 8-pair classifier cap | replay / classifier | n/a | n/a | n/a | n/a | protocol-bound |
| Record fields (no header, key, request) | `_record` | fixed key set test | n/a | n/a | `test_the_record_holds_no_credential_header_or_request` | safety-bound |
| Replay `--max-response-bytes` | CLI | required, > 0, no default | n/a | oversize replays as `unparseable` | missing/zero refused | configurable |

### 6. FLUX-scoped / digest-pinned

**Yes.** `planner_schema_diagnostics.py`, `requirement_ledger.py`, `requirement_planner.py`, `claude_client.py`, `merged_vlm_contract.py`, `merged_vlm_service.py` appear in `IMPLEMENTATION_FILES`-style source lists of `flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py`; `config.py` and any new module must be added to those lists (the new module in all four). The merge therefore needs a FLUX requal before demo 2, and committed profile digests change (digest-pin suites named in the brief).

## AUTO PROGRESS 2026-10-31T11:34:56+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-schema-diag):
  - `## r3-schema-diag`
  - `M configs/dev.yaml`
  - `M configs/evaluation/r3-gen-8gb-correction.example.yaml`
  - `M configs/evaluation/r3-gen-8gb.example.yaml`
  - `M configs/external-editor.example.yaml`
  - `M configs/external-qwen.example.yaml`
  - `M configs/external-sam3.example.yaml`
  - `M configs/external-sglang-qwen-image-2-1.example.yaml`
  - `M configs/external-vllm-omni-flux2-klein-9b.example.yaml`
  - `M configs/external-vllm-omni-flux2-klein.example.yaml`
  - `M configs/flux2-klein-native-mask.example.yaml`
  - `M configs/linux-h200.yaml`
  - `M configs/qwen-image-2-1.example.yaml`
  - `M configs/r1-c06-three-route-evaluation.example.yaml`
  - `M configs/r1-gemini-planner-e2e.example.yaml`
  - `... 29 more lines`
- last changed files: `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-schema-diag\tests\unit\test_planner_failure_capture.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-schema-diag\tests\unit\test_planner_schema_codes.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-schema-diag\tests\unit\claude_fixtures.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-schema-diag\tasks\R3_SCHEMA_DIAG_TASK.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-schema-diag\src\image_correction\planner_schema_diagnostics.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-schema-diag\scripts\replay_planner_schema_failure.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-schema-diag\src\image_correction\planner_failure_replay.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-schema-diag\src\image_correction\planner_failure_capture.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-schema-diag\configs\services\correction.example.yaml`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-schema-diag\configs\r1-white-mug-e2e.example.yaml`
- last assistant text: Status: writing the code-mapping tests (table-driven, introspection and Hypothesis).
